# CNN & Report Generation - File & Component Mapping

## 📂 File Structure

```
d:\New folder\5
│
├── 📱 FRONTEND (React Native/Expo)
│   └── medical-mobile/
│       ├── src/
│       │   ├── screens/
│       │   │   └── MedicalRapportScreen.tsx ⭐ [Main CNN analysis screen]
│       │   │       - Image upload/capture
│       │   │       - WebSocket connection
│       │   │       - Patient context
│       │   │       - Report display
│       │   │
│       │   ├── components/
│       │   │   ├── MedicalReportDisplay.tsx ⭐ [Report + prediction display]
│       │   │   │   - PredictionCard: Shows CNN result & confidence
│       │   │   │   - ReportTextCard: Medical report text
│       │   │   │   - StatusIndicator: Generation progress
│       │   │   │
│       │   │   └── GradCAMOverlay.tsx ⭐ [Visualization overlay]
│       │   │       - Displays heatmap overlay on image
│       │   │       - Attention visualization
│       │   │
│       │   ├── services/
│       │   │   └── medicalReportService.ts ⭐ [WebSocket client]
│       │   │       - connect(wsUrl): Initialize WebSocket
│       │   │       - generateReport(imageBase64, patientInfo)
│       │   │       - downloadOverlay(overlayPath)
│       │   │       - disconnect()
│       │   │
│       │   ├── hooks/
│       │   │   └── useReportGeneration.ts ⭐ [Report generation hook]
│       │   │       - useReportGeneration(options)
│       │   │       - Manages: isConnected, isGenerating, error, report
│       │   │
│       │   └── stores/
│       │       └── medicalReportStore.ts ⭐ [Zustand state]
│       │           - currentReport
│       │           - reportHistory
│       │           - isGenerating
│       │           - error
│       │
│       ├── MEDICAL_REPORT_INTEGRATION.md [Integration guide]
│       ├── CNN_LLM_RAPPORT_README.md [Implementation docs]
│       └── IMPLEMENTATION_SUMMARY.md [Architecture]
│
│
├── 🔌 BACKEND (FastAPI)
│   └── backend/
│       ├── app.py
│       │   └── Line 133: Register rapport routes
│       │       router.include_router(rapport_router, prefix="/api/rapport")
│       │
│       └── routes/
│           └── rapport_routes.py ⭐ [Report endpoints]
│               ├── POST /generate ⭐
│               │   └── request.image_path: str
│               │       request.patient_id: Optional[str]
│               │       request.user_id: Optional[str]
│               │
│               ├── POST /from_prediction ⭐
│               │   └── request.prediction_result: Dict
│               │       request.patient_id: Optional[str]
│               │
│               ├── GET /{rapport_id} ⭐
│               │   └── Retrieve saved report
│               │
│               └── GET /list/{patient_id} ⭐
│                   └── List patient reports
│
│
├── 🤖 AGENTS (MCP Services)
│   └── agents/
│       └── rapportAgent/ ⭐ [Main CNN+LLM service]
│           └── main.py
│               ├── RapportAgent class
│               │   ├── __init__(): Initialize predictor & LLM
│               │   │
│               │   ├── generate_from_image(image_path, patient_info, save_overlay)
│               │   │   ├── Step 1: predict.py → CNN prediction
│               │   │   ├── Step 2: Ollama → LLM report generation
│               │   │   └── Step 3: Save report + overlay
│               │   │
│               │   ├── generate_from_prediction(prediction, patient_info)
│               │   │   ├── Skip CNN step
│               │   │   ├── Go directly to LLM
│               │   │   └── Save report
│               │   │
│               │   ├── get_report(rapport_id)
│               │   │   └── Retrieve saved report
│               │   │
│               │   ├── _call_llm(prompt)
│               │   │   ├── HTTP request to Ollama
│               │   │   ├── Model: mistral:7b-instruct
│               │   │   └── Return: Report text or fallback
│               │   │
│               │   └── _build_report_prompt(prediction, patient_info)
│               │       └── Build French medical prompt
│               │
│               ├── Configuration
│               │   ├── BUS_URL: ws://localhost:8765
│               │   ├── OLLAMA_URL: http://localhost:11434
│               │   ├── OLLAMA_MODEL: mistral:7b-instruct
│               │   ├── MODEL_PATH: data/models/resnet_tumor_classifier.pth
│               │   ├── REPORTS_DIR: data/reports/
│               │   └── OVERLAYS_DIR: data/overlays/
│               │
│               └── Error handling
│                   └── Line 187: _fallback_report_text()
│                       "Service de génération de rapport temporairement indisponible..."
│
│
├── 🧠 AI/ML (CNN & Models)
│   ├── core/
│   │   └── brainTumorSegmentationTool/ ⭐ [CNN prediction engine]
│   │       ├── cnn_model.py ⭐
│   │       │   ├── CNNModel class
│   │       │   │   ├── Base: ResNet18 (pretrained)
│   │       │   │   ├── Classes: Normal (0), Tumor (1)
│   │       │   │   └── get_model(num_classes)
│   │       │   │
│   │       │   └── Device selection (CPU/GPU)
│   │       │
│   │       ├── predict.py ⭐
│   │       │   ├── MRIPredictor class
│   │       │   │   ├── __init__(model_path, device)
│   │       │   │   ├── predict_with_gradcam(image_path, output_path, alpha)
│   │       │   │   ├── _validate_image(image_path)
│   │       │   │   └── Grad-CAM on layer4[-1]
│   │       │   │
│   │       │   └── Output format
│   │       │       ├── class_name: "Normal" or "Tumor"
│   │       │       ├── confidence: 0.0-1.0
│   │       │       ├── probabilities: {Normal: x, Tumor: y}
│   │       │       └── overlay_saved: path/to/overlay.jpg
│   │       │
│   │       └── visualisation/
│   │           ├── gradcam.py [GradCAM computation]
│   │           └── overlay.py [Heatmap overlay]
│   │
│   ├── assistant_ia/ [Optional RAG]
│   │   └── rag/
│   │       └── medical_rag.py
│   │           ├── MedicalRAG class
│   │           ├── Vector database: Chroma
│   │           ├── Embeddings: nomic-embed-text
│   │           └── Load medical documents (PDF, TXT, MD)
│   │
│   └── data/
│       ├── models/
│       │   └── resnet_tumor_classifier.pth [Trained model]
│       ├── reports/
│       │   └── report_*.json [Generated reports]
│       └── overlays/
│           └── overlay_*.jpg [Grad-CAM visualizations]
│
│
├── 🚀 SERVICE ORCHESTRATION
│   ├── start_services.ps1 ⭐ [Service startup script]
│   │   ├── Start backend
│   │   ├── Start MCP bus
│   │   └── Start rapport agent
│   │
│   ├── mcp-bus/
│   │   ├── server.py [MCP bus main]
│   │   └── Dockerfile
│   │
│   └── run_all.py [Alternative startup]
│
│
└── 📚 DOCUMENTATION
    ├── CNN_REPORT_GENERATION_ANALYSIS.md ⭐ [Comprehensive guide]
    ├── QUICK_REFERENCE.md ⭐ [Quick reference]
    ├── MEDICAL_REPORT_INTEGRATION.md [Frontend integration]
    ├── CNN_LLM_RAPPORT_README.md [Implementation details]
    ├── IMPLEMENTATION_SUMMARY.md [Architecture overview]
    └── APPOINTMENT_SYSTEM_FLOW.md
```

---

## 🔗 Data Flow Diagram

```
┌─────────────────┐
│   Mobile App    │
│  MedicalRapport │
│    Screen       │
└────────┬────────┘
         │
         │ 1. User selects image + patient info
         │
         ▼
┌─────────────────────────────┐
│ medicalReportService        │
│ - connect(ws://...)         │
│ - generateReport(image...)  │
└────────┬────────────────────┘
         │
         │ 2. WebSocket send
         │    {type: 'request', capability: 'rapport.generate'}
         │
         ▼
┌─────────────────────────────┐
│ MCP Bus                     │
│ ws://localhost:8765         │
│ Router                      │
└────────┬────────────────────┘
         │
         │ 3. Route to service
         │
         ▼
┌──────────────────────────────┐
│ RapportAgent                 │
│ Service ID: rapport_agent    │
└──────┬───────────────────────┘
       │
       ├─────────────────────────────────────┐
       │                                     │
       ▼                                     ▼
   ┌─────────────┐                  ┌──────────────┐
   │ Step 1: CNN │                  │ Step 2: LLM  │
   └─────────────┘                  └──────────────┘
       │                                     │
       ├─ Load model                        ├─ Build prompt
       ├─ Predict with gradcam             ├─ Call Ollama API
       ├─ Save overlay                     └─ Generate report
       │                                       (or fallback)
       └─ Get prediction dict
                                                │
                                    ┌───────────┘
                                    │
                                    ▼
            ┌───────────────────────────────────────┐
            │ Save Report                           │
            │ data/reports/report_{id}.json         │
            │ data/overlays/overlay_{id}.jpg        │
            └────────┬────────────────────────────┘
                     │
                     │ Return response
                     │
                     ▼
         ┌──────────────────────────┐
         │ Backend Response         │
         │ {success: true, report}  │
         └────────┬─────────────────┘
                  │
                  │ WebSocket response
                  │
                  ▼
         ┌──────────────────────────┐
         │ Mobile App               │
         │ MedicalReportDisplay     │
         │ - Show prediction        │
         │ - Show report text       │
         │ - Show overlay           │
         └──────────────────────────┘
```

---

## 🔄 API Call Sequence

```
1. Mobile App → POST /api/rapport/generate
   {
     "image_path": "path/to/image.jpg",
     "patient_id": "patient_123",
     "user_id": "user_456"
   }

2. Backend → MCP Bus (async request)
   capability: "rapport.generate"
   data: {
     "image_path": "...",
     "patient_info": {...},
     "save_overlay": true
   }
   timeout: 120s

3. Rapport Agent → CNN Prediction
   MRIPredictor.predict_with_gradcam()
   ↓
   Returns:
   {
     "success": true,
     "class_name": "Tumor",
     "confidence": 0.95,
     "probabilities": {...},
     "overlay_saved": "data/overlays/overlay_abc123.jpg"
   }

4. Rapport Agent → LLM (Ollama)
   HTTP POST http://localhost:11434/api/generate
   model: "mistral:7b-instruct"
   prompt: "[Build French medical report prompt]"
   ↓
   Returns: report_text

5. Rapport Agent → Save Report
   File: data/reports/report_abc123.json
   {
     "id": "abc123",
     "prediction": {...},
     "report_text": "...",
     "overlay_path": "...",
     ...
   }

6. Rapport Agent → Response
   {
     "success": true,
     "report": {
       "id": "abc123",
       "report_text": "...",
       "prediction": {...},
       "overlay_path": "..."
     }
   }

7. Backend → Mobile App
   HTTP 200 OK
   {
     "success": true,
     "rapport_id": "abc123",
     "report_text": "...",
     "prediction": {...},
     "overlay_path": "..."
   }

8. Mobile App → Display Report
   MedicalReportDisplay component renders:
   - Prediction card
   - Report text card
   - Overlay image (fetched from backend)
```

---

## 📊 Component Interaction Matrix

```
┌──────────────────┬──────────────────┬──────────────────┬──────────────────┐
│ Component        │ Uses             │ Calls            │ Sends To         │
├──────────────────┼──────────────────┼──────────────────┼──────────────────┤
│ MedicalRapport   │ medicalReport    │ pickImage()      │ WebSocket        │
│ Screen           │ Service          │ generateReport() │ (via service)    │
│                  │ useReportGen     │ downloadOverlay()│                  │
│                  │ Hook             │                  │                  │
├──────────────────┼──────────────────┼──────────────────┼──────────────────┤
│ useReportGen     │ medicalReport    │ generateReport() │ Store updates    │
│ Hook             │ Service          │ connect()        │ Error callbacks  │
│                  │ error handling   │ disconnect()     │                  │
├──────────────────┼──────────────────┼──────────────────┼──────────────────┤
│ medicalReport    │ WebSocket        │ connect(wsUrl)   │ RapportAgent     │
│ Service          │ Browser API      │ send({...})      │ (via WebSocket)  │
│                  │                  │ close()          │                  │
├──────────────────┼──────────────────┼──────────────────┼──────────────────┤
│ MedicalReport    │ report object    │ render()         │ Screen display   │
│ Display          │ prediction card  │ calculate %      │                  │
│                  │ report text card │                  │                  │
├──────────────────┼──────────────────┼──────────────────┼──────────────────┤
│ Backend routes   │ MCP client       │ mcp_client.      │ Mobile app       │
│                  │ database         │ request()        │ (HTTP response)  │
│                  │                  │ logging          │                  │
├──────────────────┼──────────────────┼──────────────────┼──────────────────┤
│ RapportAgent     │ MRIPredictor     │ predict_with_    │ Backend          │
│                  │ Ollama API       │ gradcam()        │ (MCP Bus)        │
│                  │ File system      │ _call_llm()      │                  │
│                  │ JSON storage     │ json.dump()      │                  │
├──────────────────┼──────────────────┼──────────────────┼──────────────────┤
│ MRIPredictor     │ CNN model        │ forward()        │ RapportAgent     │
│                  │ Grad-CAM         │ gradcam.        │ (Python return)  │
│                  │ Image processing │ generate()      │                  │
│                  │ OpenCV           │ _validate_image()│                  │
├──────────────────┼──────────────────┼──────────────────┼──────────────────┤
│ CNNModel         │ ResNet18         │ model.forward()  │ Prediction       │
│                  │ (pretrained)     │ return logits    │ data to          │
│                  │                  │                  │ MRIPredictor     │
│                  │                  │                  │                  │
└──────────────────┴──────────────────┴──────────────────┴──────────────────┘
```

---

## 🔐 Error Handling Flow

```
┌─────────────────────────────────────┐
│ Error Event                         │
└────────────────┬────────────────────┘
                 │
                 ▼
    ┌────────────────────────────┐
    │ Where did it occur?        │
    └────────┬───────────────────┘
             │
      ┌──────┼──────┬──────────────┬──────────────┐
      │      │      │              │              │
      ▼      ▼      ▼              ▼              ▼
    [CNN] [LLM] [Network] [Image] [Storage]
      │      │      │              │              │
      │      ▼      │              │              │
      │   Ollama    │              │              │
      │   failed?   │              │              │
      │    │        │              │              │
      │    ├─ YES ──┼──────────────┴──────────────┘
      │    │        │
      │    ▼        ▼
      │  Fallback   Catch &
      │  Message    Log error
      │    │        │
      │    └────┬───┘
      │         ▼
      │   Return error
      │   to client
      │         │
      └─────────┼──────┐
                │      │
                ▼      ▼
          [Backend] [Mobile]
          HTTP      Handle
          Error     Display
```

---

## 🎯 State Management Flow

### Mobile App State (Zustand)

```
useMedicalReportStore
├── currentReport: MedicalReport | null
│   └── Updated by: setCurrentReport(report)
│   └── Used by: MedicalReportDisplay
│
├── reportHistory: MedicalReport[]
│   └── Updated by: addReportToHistory(report)
│   └── Used by: ReportHistoryScreen
│
├── isGenerating: boolean
│   └── Updated by: setIsGenerating(bool)
│   └── Used by: Show loading spinner
│
├── isLoadingReport: boolean
│   └── Updated by: setIsLoadingReport(bool)
│   └── Used by: Show skeleton/placeholder
│
└── error: string | null
    └── Updated by: setError(msg)
    └── Used by: Alert/error message
```

### Hook State (useReportGeneration)

```
useReportGeneration
├── isConnected: boolean
│   └── WebSocket connection status
│   └── Auto-retry on failure
│
├── isGenerating: boolean
│   └── Report generation in progress
│
├── report: MedicalReport | null
│   └── Generated report data
│
├── error: string | null
│   └── Error message with retry info
│
└── generateReport()
    └── Async function
    └── Validates connection
    └── Updates state
    └── Calls callbacks
```

---

## 🔧 Configuration Summary

### Environment Variables

```bash
# MCP & Communication
MCP_BUS_URL=ws://localhost:8765

# LLM (Ollama)
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL_FR=mistral:7b-instruct

# Model
CNN_MODEL_PATH=data/models/resnet_tumor_classifier.pth

# Auto-created directories
# data/reports/
# data/overlays/
```

### Service Ports

```
Service         Host:Port       Protocol    Purpose
─────────────────────────────────────────────────────
Frontend        expo:8081       HTTP        Mobile app
Backend         localhost:8000  HTTP        API endpoints
MCP Bus         localhost:8765  WebSocket   Service routing
Ollama          localhost:11434 HTTP        LLM inference
Medical Report  localhost:8765  WebSocket   Agent service
```

---

## ✅ Testing Checklist

```
□ Ollama running and Mistral model pulled
□ Backend server running (port 8000)
□ MCP bus running (port 8765)
□ Rapport agent running and connected
□ CNN model file exists
□ Data directories created
□ Mobile app connects to WebSocket
□ Image upload works
□ Report generation completes
□ Overlay image displays correctly
□ Report text renders properly
□ Error handling works (disconnect service)
□ Fallback message appears when LLM unavailable
```

