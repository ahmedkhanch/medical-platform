# CNN & Report Generation - Quick Reference

## 🔍 Error Message

**"Service de génération de rapport indisponible"**
- **File:** [agents/rapportAgent/main.py](agents/rapportAgent/main.py#L187) (Line 187)
- **Trigger:** Ollama/LLM connection failure
- **Fix:** Ensure Ollama running on `OLLAMA_URL` (default: http://localhost:11434)

---

## 📱 CNN Analysis Screen

**File:** [medical-mobile/src/screens/MedicalRapportScreen.tsx](medical-mobile/src/screens/MedicalRapportScreen.tsx)

**Components:**
- Image picker (gallery/camera)
- Patient context inputs
- WebSocket connection status
- Real-time report generation
- Prediction display + Grad-CAM overlay

---

## 🔌 API Endpoints

| Method | Endpoint | Purpose | Timeout |
|--------|----------|---------|---------|
| POST | `/api/rapport/generate` | Full CNN+LLM pipeline | 120s |
| POST | `/api/rapport/from_prediction` | LLM only (existing prediction) | 30s |
| GET | `/api/rapport/{id}` | Retrieve report by ID | 10s |
| GET | `/api/rapport/list/{patient_id}` | List patient reports | 10s |

**Base URL:** http://localhost:8000/api/rapport

---

## 🤖 Rapport Agent Service

**File:** [agents/rapportAgent/main.py](agents/rapportAgent/main.py)

**Key Info:**
- Service ID: `rapport_agent`
- MCP Bus: `ws://localhost:8765`
- Capabilities: `rapport.generate`, `rapport.from_prediction`, `rapport.get`

**Environment:**
```bash
MCP_BUS_URL=ws://localhost:8765
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL_FR=mistral:7b-instruct
CNN_MODEL_PATH=data/models/resnet_tumor_classifier.pth
```

---

## 🧠 CNN Architecture

**File:** [core/brainTumorSegmentationTool/](core/brainTumorSegmentationTool/)

- **Model:** ResNet18 (pretrained)
- **Classes:** Normal (0), Tumor (1)
- **Output:** Confidence + Probabilities
- **Visualization:** Grad-CAM heatmap

**Key Files:**
- `cnn_model.py` - Model definition
- `predict.py` - Prediction pipeline (MRIPredictor class)

---

## 🧵 LLM Integration

**LLM:** Mistral 7B Instruct (via Ollama)
**Method:** Direct HTTP API to Ollama
**Prompt Template:** Medical report structure (FR)
**Fallback:** If LLM fails, returns generic message

**Code Location:** [agents/rapportAgent/main.py](agents/rapportAgent/main.py#L160-189) (`_call_llm()` method)

---

## 📲 Mobile Frontend

**Service:** [medical-mobile/src/services/medicalReportService.ts](medical-mobile/src/services/medicalReportService.ts)
- WebSocket protocol
- Base64 image transmission
- 3-minute timeout
- Auto-reconnect logic

**Hook:** [medical-mobile/src/hooks/useReportGeneration.ts](medical-mobile/src/hooks/useReportGeneration.ts)
- State management (isConnected, isGenerating, error)
- Exponential backoff retry
- Error callbacks

**Store:** [medical-mobile/src/stores/medicalReportStore.ts](medical-mobile/src/stores/medicalReportStore.ts)
- Zustand state management
- Report history tracking
- Patient report filtering

---

## 🔄 Complete Flow

```
1. User selects MRI image in app
   ↓
2. App connects WebSocket → rapport_agent
   ↓
3. Agent runs CNN prediction (ResNet18)
   → Generates Grad-CAM overlay
   ↓
4. Agent calls Ollama LLM for report
   ↓
5. Report + overlay saved to data/
   ↓
6. App displays report with visualization
```

---

## 🚀 Service Startup

```powershell
# Start from project root
.\start_services.ps1

# Starts:
# - Backend (FastAPI)
# - Rapport agent (MCP)
# - MCP bus
# - Ollama required separately
```

---

## 📊 Report Structure

**Saved to:** `data/reports/report_{id}.json`

```json
{
  "id": "unique_id",
  "created_at": "ISO timestamp",
  "image_path": "path/to/image",
  "overlay_path": "data/overlays/overlay_id.jpg",
  "patient_info": {"name": "", "age": "", "gender": "", "id": ""},
  "prediction": {
    "class_name": "Normal|Tumor",
    "confidence": 0.95,
    "probabilities": {"Normal": 0.05, "Tumor": 0.95},
    "timestamp": ""
  },
  "report_text": "Generated medical report...",
  "status": "generated"
}
```

---

## 🔑 Key Classes & Methods

| File | Class | Method | Purpose |
|------|-------|--------|---------|
| [agents/rapportAgent/main.py](agents/rapportAgent/main.py#L85) | RapportAgent | generate_from_image() | CNN+LLM pipeline |
| [agents/rapportAgent/main.py](agents/rapportAgent/main.py#L160) | RapportAgent | _call_llm() | LLM report generation |
| [core/brainTumorSegmentationTool/predict.py](core/brainTumorSegmentationTool/predict.py#L24) | MRIPredictor | predict_with_gradcam() | CNN prediction + visualization |
| [medical-mobile/src/services/medicalReportService.ts](medical-mobile/src/services/medicalReportService.ts#L31) | medicalReportService | generateReport() | Mobile WebSocket client |

---

## ✅ Verification Steps

1. **Ollama Running:**
   ```bash
   curl http://localhost:11434/api/tags
   ```

2. **MCP Bus Running:**
   ```bash
   # Check process on port 8765
   ```

3. **Rapport Agent Connected:**
   - Check console output for ✅ markers
   - Verify "MRIPredictor chargé"

4. **Backend Ready:**
   - POST to `/api/rapport/generate` returns 503 = agent not connected
   - Returns 200 = successful

5. **Model File:**
   ```bash
   ls data/models/resnet_tumor_classifier.pth
   ```

---

## 🐛 Debug Commands

```bash
# Monitor rapport agent logs
tail -f agents/rapportAgent/main.py

# Test LLM directly
curl -X POST http://localhost:11434/api/generate \
  -d '{"model":"mistral:7b-instruct","prompt":"test"}'

# Check saved reports
ls data/reports/
ls data/overlays/

# Test backend endpoint
curl -X POST http://localhost:8000/api/rapport/generate \
  -H "Content-Type: application/json" \
  -d '{"image_path":"test.jpg"}'
```

---

## 📋 Configuration Checklist

- [ ] Ollama installed & running (port 11434)
- [ ] Mistral model pulled: `ollama pull mistral:7b-instruct`
- [ ] CNN model file: `data/models/resnet_tumor_classifier.pth`
- [ ] Backend running: `python backend/app.py`
- [ ] MCP bus running: `python mcp-bus/server.py`
- [ ] Rapport agent running: `python agents/rapportAgent/main.py`
- [ ] Mobile app configured with correct WS URL
- [ ] Data directories created: `data/reports/`, `data/overlays/`

---

## 📚 Documentation Files

- [MEDICAL_REPORT_INTEGRATION.md](medical-mobile/MEDICAL_REPORT_INTEGRATION.md) - Integration guide
- [CNN_LLM_RAPPORT_README.md](medical-mobile/CNN_LLM_RAPPORT_README.md) - Frontend docs
- [IMPLEMENTATION_SUMMARY.md](medical-mobile/IMPLEMENTATION_SUMMARY.md) - Architecture overview

