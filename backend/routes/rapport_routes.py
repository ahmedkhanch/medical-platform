"""
backend/routes/rapport_routes.py
Routes for medical report generation — connected to rapport agent via MCP bus.

Endpoints:
  - POST /api/rapport/generate        : Generate report from IRM image
  - POST /api/rapport/from_prediction : Generate report from CNN prediction result
  - GET  /api/rapport/{rapport_id}    : Get existing report by ID
"""

import json
import logging
from typing import Dict, Any, Optional

from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

from ..services.mcp_client import mcp_client
from ..services.auth_service import auth_service

logger = logging.getLogger(__name__)
router = APIRouter()
bearer = HTTPBearer(auto_error=False)


# ── JWT optionnel ─────────────────────────────────────────────
async def get_optional_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    if not credentials:
        return None
    return await auth_service.get_current_user(credentials.credentials)


# ══════════════════════════════════════════════════════════════
# SCHÉMAS PYDANTIC
# ══════════════════════════════════════════════════════════════

class ReportGenerateRequest(BaseModel):
    """Request schema for generating a report from an image."""
    image_path: str
    patient_id: Optional[str] = None
    user_id: Optional[str] = "anonymous"


class ReportFromPredictionRequest(BaseModel):
    """Request schema for generating a report from CNN prediction result."""
    prediction_result: Dict[str, Any]
    patient_id: Optional[str] = None
    user_id: Optional[str] = "anonymous"
    image_path: Optional[str] = None


# ══════════════════════════════════════════════════════════════
# RAPPORT ROUTES
# ══════════════════════════════════════════════════════════════

@router.post("/generate")
async def generate_report(
    request: ReportGenerateRequest,
    user=Depends(get_optional_user),
):
    """
    Generate medical report from IRM image — FULL PIPELINE.
    
    This endpoint implements the COMPLETE pipeline:
      1. CNN Prediction: MRIPredictor.predict_with_gradcam() on image
      2. Report Generation: Generates medical report via Mistral LLM
      3. Saves report & Grad-CAM overlay visualization
      4. Returns: rapport_id, report text, predictions, overlay path
    
    For reports from pre-computed CNN predictions, use /from_prediction instead.
    
    Called by: reportService.ts → generateReport()
    """
    user_id = request.user_id or (str(user["id"]) if user else "anonymous")
    
    if not request.image_path:
        raise HTTPException(status_code=400, detail="image_path is required")
    
    try:
        logger.info("📊 Generating report (full CNN+LLM pipeline) from: %s (user: %s)", 
                    request.image_path, user_id)
        
        # Build patient_info dict for context
        patient_info = {}
        if request.patient_id:
            patient_info["patient_id"] = request.patient_id
        if user_id and user_id != "anonymous":
            patient_info["user_id"] = user_id
        
        result = await mcp_client.request(
            capability="rapport.generate",
            data={
                "image_path": request.image_path,
                "patient_info": patient_info,  # ✅ Correct parameter name
                "save_overlay": True,  # ✅ Always save visualization
            },
            timeout=120,  # CNN prediction can take 60-90s + LLM generation
        )
        
        logger.info("✅ Agent response: %s", result)
        
        # Check if we got a mock response (agent not connected)
        if result.get("message", "").startswith("Mock:"):
            logger.error("❌ AGENT NOT REGISTERED - Got mock response: %s", result)
            raise HTTPException(status_code=503, detail="rapportAgent is not connected to MCP bus. Make sure it's running!")
        
        logger.info("✅ Report generated (CNN+LLM complete): %s", result)
        
        # Check if there was an error from the agent
        if not result.get("success"):
            logger.error("❌ Agent returned error: %s", result.get("error"))
            raise HTTPException(status_code=500, detail=f"Agent error: {result.get('error', 'Unknown error')}")
        
        # Agent returns {"success": True, "report": {...}} so unwrap it
        report = result.get("report", {})
        
        if not report:
            logger.error("❌ Agent returned empty report: %s", result)
            raise HTTPException(status_code=500, detail="Agent returned no report data")
        
        return {
            "success": True,
            "rapport_id": report.get("id"),
            "report_text": report.get("report_text"),
            "prediction": report.get("prediction"),
            "overlay_path": report.get("overlay_path"),
            "created_at": report.get("created_at"),
        }
    
    except Exception as e:
        logger.error("❌ rapport.generate failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Report generation failed (CNN+LLM pipeline): {str(e)}")


@router.post("/from_prediction")
async def generate_from_prediction(
    request: ReportFromPredictionRequest,
    user=Depends(get_optional_user),
):
    """
    Generate medical report from existing CNN prediction result — LLM ONLY.
    
    This endpoint skips the CNN step and goes directly to report generation:
      1. SKIPPED: CNN prediction (you provide it)
      2. Report Generation: Generates medical report via Mistral LLM
      3. Saves report with metadata
      4. Returns: rapport_id, report text, predictions
    
    Use this when:
      - CNN prediction already computed (avoid recomputation)
      - Batch processing predictions
      - External CNN results
    
    For full pipeline (image → CNN → report), use /generate instead.
    
    Called by: reportService.ts → generateFromPrediction()
    """
    user_id = request.user_id or (str(user["id"]) if user else "anonymous")
    
    if not request.prediction_result:
        raise HTTPException(status_code=400, detail="prediction_result is required")
    
    try:
        logger.info("📊 Generating report (LLM only) from prediction (user: %s)", user_id)
        
        # Build patient_info dict for context
        patient_info = {}
        if request.patient_id:
            patient_info["patient_id"] = request.patient_id
        if user_id and user_id != "anonymous":
            patient_info["user_id"] = user_id
        
        result = await mcp_client.request(
            capability="rapport.from_prediction",
            data={
                "prediction": request.prediction_result,  # ✅ Correct parameter name
                "patient_info": patient_info,  # ✅ Correct parameter structure
            },
            timeout=30,  # LLM generation only (10-20s typically)
        )
        
        logger.info("✅ Report generated (LLM only): %s", result.get("id", "unknown"))
        
        # Agent returns {"success": True, "report": {...}} so unwrap it
        report = result.get("report", {})
        
        return {
            "success": True,
            "rapport_id": report.get("id"),
            "report_text": report.get("report_text"),
            "prediction": report.get("prediction"),
            "created_at": report.get("created_at"),
        }
    
    except Exception as e:
        logger.error("❌ rapport.from_prediction failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Report generation failed (LLM only): {str(e)}")


@router.get("/{rapport_id}")
async def get_report(
    rapport_id: str,
    user=Depends(get_optional_user),
):
    """
    Retrieve existing report by ID.
    
    Returns:
      - rapport_id: Unique report identifier
      - content: Medical report text
      - prediction: CNN prediction details
      - overlay_path: Path to Grad-CAM visualization
      - created_at: Timestamp
    
    Called by: reportService.ts → getReport()
    """
    try:
        logger.info("🔍 Fetching report: %s", rapport_id)
        
        result = await mcp_client.request(
            capability="rapport.get",
            data={
                "rapport_id": rapport_id,
            },
            timeout=10,
        )
        
        if not result.get("success"):
            raise HTTPException(status_code=404, detail="Report not found")
        
        logger.info("✅ Report retrieved: %s", rapport_id)
        return result
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error("❌ rapport.get failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to retrieve report: {str(e)}")


@router.get("/list/{patient_id}")
async def list_patient_reports(
    patient_id: str,
    limit: int = 10,
    user=Depends(get_optional_user),
):
    """
    List all reports for a patient.
    
    Called by: reportService.ts → listPatientReports()
    """
    try:
        logger.info("📋 Listing reports for patient: %s", patient_id)
        
        result = await mcp_client.request(
            capability="rapport.list",
            data={
                "patient_id": patient_id,
                "limit": limit,
            },
            timeout=10,
        )
        
        return result
    
    except Exception as e:
        logger.error("❌ rapport.list failed: %s", e)
        # Don't fail if list capability not available
        return {
            "success": True,
            "rapports": [],
            "patient_id": patient_id,
            "message": "Listing not available",
        }
