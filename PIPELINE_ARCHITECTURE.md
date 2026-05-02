# MediSfax LLM Pipeline Architecture

## 📋 Overview
This document explains how the current pipeline works and how to upgrade it so the LLM can directly execute actions instead of just routing to agents.

---

## 🔄 CURRENT PIPELINE: "Query-Based Tool Selection"

### How It Works (Step-by-Step)

```
User Input → Language Detection → Intent Detection → Tool Selection → MCP Agent → Result → Response
```

### File Flow Breakdown

#### 1. **User Message Enters** → `backend/routes/assistant_routes.py`
```python
@router.post("/message")
async def chat_endpoint(request: ChatRequest):
    message = request.message  # "Je veux prendre RDV demain"
    user_id = request.user_id
    user_context = request.context
```

**Files involved:**
- [backend/routes/assistant_routes.py](backend/routes/assistant_routes.py#L220) - Entry point

---

#### 2. **Language & Intent Detection** → `backend/services/language_router.py`
```python
# Detect what language user is speaking
language, confidence = await LanguageRouter.detect_language(message)
# Output: Language.FRENCH (0.85)

# Detect what they want to do
intent, intent_conf = await LanguageRouter.detect_intent(message, language)
# Output: Intent.APPOINTMENT (0.9)
```

**Files involved:**
- [backend/services/language_router.py](backend/services/language_router.py#L65) - LanguageRouter class
- Methods:
  - `detect_language()` - Analyzes text for Tunisian/Arabic/English/French markers
  - `detect_intent()` - Matches keywords to intents (APPOINTMENT, DOCTOR_SEARCH, etc)
  - `is_emergency()` - Checks for urgency keywords

---

#### 3. **Tool Selection** → `ToolSelector` (Still in language_router.py)

**Current approach:** Use LLM to pick the right tool
```python
tool_selector = ToolSelector(llm_router)

# ToolSelector asks the LLM: "Which tool should we use?"
tool_name, tool_params = await tool_selector.select_tool(
    message=message,
    language=language,
    user_context=user_context
)
# Output: 
# {
#   "tool": "appointment.create",
#   "params": {"doctor_id": "doc123", "date": "2026-04-23", ...}
# }
```

**Code location:**
- [backend/services/language_router.py](backend/services/language_router.py#L249-L256) - Tools registry
- [backend/services/language_router.py](backend/services/language_router.py#L260) - ToolSelector class

---

#### 4. **Execute via MCP** → `backend/services/mcp_client.py`

MCP (Model Context Protocol) is a **message bus** that connects your backend to specialized agents.

```python
# Send request to the appropriate agent
mcp_result = await mcp_client.request(
    capability="appointment.create",  # Which agent to use
    data={
        "user_id": user_id,
        "doctor_id": "doc123",
        "date": "2026-04-23",
        "time": "14:30"
    },
    timeout=30
)
# Result: {"appointment_id": "apt_xyz", "confirmed": true, ...}
```

**File:** [backend/services/mcp_client.py](backend/services/mcp_client.py#L1)
- Connects via WebSocket to MCP bus at `ws://localhost:8765`
- Uses JSON-RPC style messaging

---

#### 5. **Agent Executes** → `agents/` folder

Specialized agents handle different domains:

```
agents/
├── appointmentAgent/main.py      ← Handles appointment.create, appointment.cancel, etc
├── doctorAgent/main.py            ← Handles doctor.search
├── patientAgent/main.py           ← Handles patient.info
├── emergencyAgent/main.py         ← Handles emergency.sos
└── pharmacyAgent/main.py          ← Handles pharmacy.find
```

**Example:** appointmentAgent receives request:
```python
# agents/appointmentAgent/main.py
async def handle_message(self, capability, data):
    if capability == "appointment.create":
        appointment = {
            "id": uuid.uuid4(),
            "doctor_id": data["doctor_id"],
            "date": data["date"],
            "time": data["time"],
            "status": "pending"
        }
        # Save to database
        save_appointment(appointment)
        return {"appointment_id": str(appointment["id"]), "confirmed": True}
```

---

#### 6. **LLM Formats Response** → Back in assistant_routes.py

```python
# Backend now has the action result
prompt = f"""
Message: "Je veux prendre RDV demain"
Action: appointment.create
Result: {{"appointment_id": "apt_xyz", "confirmed": true, ...}}

Generate a natural response in French.
"""

response_text = await llm_router.query_llm(prompt, Language.FRENCH)
# Output: "✅ Votre rendez-vous est confirmé pour demain à 14h30 avec Dr. Sayed"
```

---

## 📊 Current Pipeline Data Flow

```
Frontend (React)
    ↓
    └→ POST /api/assistant/message
       {
         "message": "Je veux prendre RDV",
         "user_id": "patient_123",
         "context": {}
       }

Backend/app.py
    ↓
    └→ FastAPI receives request

assistant_routes.py (Entry)
    ↓
    ├→ language_router.detect_language(message)
    │  └ Returns: Language.FRENCH
    │
    ├→ language_router.detect_intent(message, language)
    │  └ Returns: Intent.APPOINTMENT
    │
    └→ tool_selector.select_tool(message, language, context)
       └ Queries LLM: "Which tool from {appointment.create, doctor.search, ...}?"
          └ LLM responds: appointment.create

MCP Client (mcp_client.py)
    ↓
    └→ Sends via WebSocket to MCP Bus
       {
         "capability": "appointment.create",
         "data": {
           "user_id": "patient_123",
           "doctor_id": "doc123",
           "date": "2026-04-23",
           ...
         }
       }

MCP Bus (mcp-bus/server.py)
    ↓
    └→ Routes to appointmentAgent

appointmentAgent
    ↓
    └→ Executes: saves to database, returns result
       {
         "appointment_id": "apt_xyz",
         "status": "pending"
       }

LLM Router (for formatting)
    ↓
    └→ Queries LLM to format result as natural text
       "Votre rendez-vous est confirmé pour demain à 14h30"

Response sent back to frontend
```

---

## 🆕 PROPOSED PIPELINE: "Direct Tool Execution (Function Calling)"

### The Difference

Instead of:
1. LLM picks a tool
2. Backend executes it
3. LLM formats the result

You'll have:
1. **LLM itself generates tool calls** (like OpenAI's Function Calling)
2. Backend intercepts and executes them
3. LLM continues with results in context

### Implementation Strategy

#### Step 1: Create Tool Definition Schema
```python
# backend/services/language_router.py - Add to ToolSelector

TOOL_DEFINITIONS = {
    "appointment.create": {
        "description": "Create a new medical appointment",
        "parameters": {
            "doctor_id": {"type": "string", "description": "Doctor ID"},
            "date": {"type": "string", "format": "YYYY-MM-DD"},
            "time": {"type": "string", "format": "HH:MM"},
            "method": {"type": "string", "enum": ["in_person", "teleconsultation"]},
            "contact_mode": {"type": "string"}
        },
        "required": ["doctor_id", "date", "time"]
    },
    "doctor.search": {
        "description": "Search for doctors by specialty, location, or name",
        "parameters": {
            "specialty": {"type": "string"},
            "location": {"type": "string"},
            "name": {"type": "string"}
        }
    },
    # ... more tools
}
```

#### Step 2: Create Tool Executor Handler
```python
# backend/services/tool_executor.py (NEW FILE)

class ToolExecutor:
    def __init__(self, mcp_client):
        self.mcp_client = mcp_client
        self.tools = {...}  # TOOL_DEFINITIONS from above
    
    async def execute_tool_call(self, tool_name: str, params: dict) -> dict:
        """
        Intercepts LLM tool calls and routes them to MCP agents
        """
        if tool_name not in self.tools:
            return {"error": f"Tool not found: {tool_name}"}
        
        # Add user context
        params["user_id"] = params.get("user_id", "anonymous")
        
        try:
            result = await self.mcp_client.request(
                capability=tool_name,
                data=params,
                timeout=30
            )
            return {"success": True, "data": result}
        except Exception as e:
            return {"success": False, "error": str(e)}
```

#### Step 3: Modify LLM Router to Support Tool Calls
```python
# backend/services/language_router.py - Modify LLMRouter class

class LLMRouter:
    async def query_llm_with_tools(self, 
                                   prompt: str, 
                                   language: Language,
                                   system_prompt: str = None,
                                   tools: list = None) -> dict:
        """
        Send prompt to LLM with available tools.
        LLM can generate tool calls in addition to text responses.
        """
        messages = []
        
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        
        # Add tool definitions to context if LLM supports it
        if tools:
            tool_context = self._format_tools_for_llm(tools)
            messages.append({"role": "system", "content": tool_context})
        
        messages.append({"role": "user", "content": prompt})
        
        try:
            sess = await self.session
            async with sess.post(...) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    response = data.get("message", {}).get("content", "")
                    
                    # Parse for tool calls and text
                    tool_calls = self._parse_tool_calls(response)
                    text = self._extract_text(response)
                    
                    return {
                        "text": text,
                        "tool_calls": tool_calls,  # [{"tool": "...", "params": {...}}]
                        "raw": response
                    }
        except Exception as e:
            logger.error("LLM error: %s", e)
            return {"text": "Error", "tool_calls": []}
    
    def _parse_tool_calls(self, response: str) -> list:
        """
        Extract tool calls from LLM response.
        Format could be:
        - JSON blocks: <tool>{"tool": "name", "params": {...}}</tool>
        - XML: <tool_call name="..."><param>...</param></tool_call>
        - Custom format based on model
        """
        # Implementation depends on LLM model capabilities
        pass
    
    def _format_tools_for_llm(self, tools: list) -> str:
        """
        Format tool definitions in a way the LLM understands.
        Example: Mistral understands JSON schema or XML format
        """
        pass
```

#### Step 4: Modify Chat Endpoint
```python
# backend/routes/assistant_routes.py - Update chat_endpoint

@router.post("/message")
async def chat_endpoint(request: ChatRequest):
    message = request.message.strip()
    user_id = request.user_id or "anonymous"
    user_context = request.context or {}
    
    # Detect language
    language, _ = await language_router.detect_language(message)
    
    # Create system prompt with tool context
    tools_list = list(tool_selector.tools.keys())
    system_prompt = _build_system_prompt_with_tools(
        language=language,
        tools=tools_list,
        user_context=user_context
    )
    
    # Query LLM with tool capabilities
    llm_response = await llm_router.query_llm_with_tools(
        prompt=message,
        language=language,
        system_prompt=system_prompt,
        tools=tools_list
    )
    
    # Handle tool calls in response
    text_response = llm_response.get("text", "")
    tool_calls = llm_response.get("tool_calls", [])
    
    tool_results = []
    for tool_call in tool_calls:
        result = await tool_executor.execute_tool_call(
            tool_name=tool_call["tool"],
            params=tool_call.get("params", {})
        )
        tool_results.append({
            "tool": tool_call["tool"],
            "result": result
        })
    
    # If there were tool calls, get a final response from LLM with results
    if tool_results:
        final_prompt = f"""
        Original request: {message}
        
        Tool execution results:
        {json.dumps(tool_results, ensure_ascii=False, indent=2)}
        
        Based on these results, provide a final response to the user.
        """
        
        final_response = await llm_router.query_llm(
            final_prompt,
            language=language
        )
        
        return {
            "success": True,
            "response": final_response,
            "language": language.value,
            "tools_executed": [tc["tool"] for tc in tool_calls],
            "tool_results": tool_results,
            "mode": "direct_tool_execution"
        }
    
    # If no tool calls, just return text response
    return {
        "success": True,
        "response": text_response,
        "language": language.value,
        "mode": "direct_llm"
    }
```

#### Step 5: Update System Prompt Template
```python
# backend/routes/assistant_routes.py - Add helper function

def _build_system_prompt_with_tools(language: Language, tools: list, user_context: dict) -> str:
    """
    Creates a system prompt that teaches the LLM to use tools.
    """
    
    if language == Language.FRENCH:
        tools_str = "\n".join(f"- {tool}" for tool in tools)
        return f"""Tu es un assistant médical intelligent pour Sfax, Tunisie.
        
Tu peux utiliser les outils suivants pour aider les patients :
{tools_str}

Quand l'utilisateur demande quelque chose que tu peux faire avec un outil, utilise-le!

Format d'appel d'outil :
<tool>
{{"tool": "nom_outil", "params": {{"key": "value"}}}}
</tool>

Patient info:
- Âge: {user_context.get('age', 'non spécifié')}
- Allergies: {user_context.get('allergies', 'aucune')}

Règles importantes:
- Pas de diagnostic médical (utilise symptom.analyze)
- En cas d'urgence, recommande le 190
- Réponds avec empathie
- Utilise les outils pour les actions pratiques
"""
    
    # Similar for Arabic, Tunisian, English
    return ""
```

---

## 🔀 Comparison: Current vs. Proposed

| Aspect | **Current Pipeline** | **Proposed Pipeline** |
|--------|---------------------|----------------------|
| Tool Selection | Backend LLM picks tool | LLM generates tool calls directly |
| Execution Flow | Serial (detect → select → execute → format) | Agentic loop (LLM thinks → acts → reflects) |
| LLM Calls | 2-3 calls per message | 1-2 calls (LLM + optional reflection) |
| Latency | Slower (multiple LLM calls) | Faster (parallel execution) |
| Control | Backend-driven | LLM-driven (more autonomous) |
| Error Handling | Backend validates tool | LLM decides tool usage |
| Flexibility | Limited to predefined intents | Open-ended tool use |
| Complexity | Lower | Higher (need tool parsing) |

---

## 🛠️ Implementation Checklist

- [ ] **Step 1:** Create `TOOL_DEFINITIONS` schema in `language_router.py`
- [ ] **Step 2:** Create new `backend/services/tool_executor.py`
- [ ] **Step 3:** Add `query_llm_with_tools()` method to `LLMRouter`
- [ ] **Step 4:** Modify `chat_endpoint()` in `assistant_routes.py`
- [ ] **Step 5:** Create system prompt builder with tool context
- [ ] **Step 6:** Test with Mistral/Qwen models (check tool calling support)
- [ ] **Step 7:** Add tool call parsing (JSON/XML format based on model)
- [ ] **Step 8:** Update tests for new flow
- [ ] **Step 9:** Add monitoring for tool execution metrics

---

## 🔗 Key Files to Modify

```
backend/
├── services/
│   ├── language_router.py          ← Add TOOL_DEFINITIONS, query_llm_with_tools()
│   ├── tool_executor.py            ← NEW: Execute intercepted tool calls
│   └── mcp_client.py               ← Already handles routing
├── routes/
│   └── assistant_routes.py         ← Modify chat_endpoint() logic
└── app.py                          ← Mount tool_executor

agents/
├── appointmentAgent/main.py
├── doctorAgent/main.py
├── patientAgent/main.py
└── emergencyAgent/main.py          ← No changes needed for agents
```

---

## 🚀 Quick Start Example

Once implemented, the flow would be:

```python
# User says: "I want an appointment with Dr. Sayed tomorrow at 2pm"
user_message = "Je veux un RDV avec Dr. Sayed demain à 14h"

# LLM internally thinks and generates:
llm_thinking = """
The user wants an appointment. I need to:
1. Search for Dr. Sayed (doctor.search)
2. Check availability (appointment.check_availability)
3. Create appointment (appointment.create)

Let me start:
"""

# LLM generates tool calls:
tool_calls = [
    {"tool": "doctor.search", "params": {"name": "Sayed"}},
    {"tool": "appointment.check_availability", "params": {"doctor_id": "...", "date": "2026-04-24"}},
    {"tool": "appointment.create", "params": {"doctor_id": "...", "date": "2026-04-24", "time": "14:00"}}
]

# Backend executes them all
results = await tool_executor.execute_tool_calls(tool_calls)

# LLM sees results and generates final response:
final_response = "✅ Votre rendez-vous est confirmé demain à 14h avec Dr. Sayed (Cabinet Sfax)"
```

---

## 📚 Related Files

- [language_router.py](backend/services/language_router.py) - Current tool selection
- [assistant_routes.py](backend/routes/assistant_routes.py) - Chat endpoint
- [mcp_client.py](backend/services/mcp_client.py) - MCP communication
- [appointmentAgent/main.py](agents/appointmentAgent/main.py) - Example agent implementation
