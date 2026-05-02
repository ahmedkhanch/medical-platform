# Start MediSfax Services
# This script starts all required services for the medical application

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $ScriptDir ".venv\Scripts\python.exe"

Write-Host "Starting MediSfax Services..." -ForegroundColor Green
Write-Host ""

# Start run_all.py (backend, assistant, other agents) in new window
Write-Host "Starting main services (backend, agents)..." -ForegroundColor Cyan
Write-Host "   This will run in a new window" -ForegroundColor Gray
Write-Host ""

$mainServicesScript = @"
`$venvPython = '$venvPython'
Write-Host 'Main Services (Backend, Assistant, Agents)' -ForegroundColor Green
Write-Host 'Starting services...' -ForegroundColor Gray
Write-Host ''
& `$venvPython '$ScriptDir\run_all.py'
"@

Start-Process powershell -ArgumentList "-NoExit", "-Command", $mainServicesScript

# Wait a moment for services to start
Start-Sleep -Seconds 8

# Start rapportAgent in a new PowerShell window
Write-Host "Starting rapportAgent in new window..." -ForegroundColor Cyan
$rapportAgentScript = @"
`$venvPython = '$venvPython'
Write-Host 'rapportAgent Terminal' -ForegroundColor Green
Write-Host 'rapportAgent is connecting to MCP bus...' -ForegroundColor Gray
Write-Host ''
& `$venvPython '$ScriptDir\agents\rapportAgent\main.py'
"@

Start-Process powershell -ArgumentList "-NoExit", "-Command", $rapportAgentScript

Write-Host ""
Write-Host "All services started!" -ForegroundColor Green
Write-Host ""
Write-Host "Services running:" -ForegroundColor Yellow
Write-Host "  - Backend API (FastAPI):        http://localhost:8000 (0.0.0.0:8000)" -ForegroundColor White
Write-Host "  - MCP Bus (WebSocket):          ws://localhost:8765" -ForegroundColor White
Write-Host "  - Ollama LLM:                   http://localhost:11434" -ForegroundColor White
Write-Host ""
Write-Host "Mobile App Connection:" -ForegroundColor Yellow
Write-Host "  - Android Emulator:             http://10.0.2.2:8000" -ForegroundColor White
Write-Host "  - iOS Simulator:                http://localhost:8000" -ForegroundColor White
Write-Host "  - Physical Device:              http://[YOUR_MACHINE_IP]:8000" -ForegroundColor White
Write-Host ""
Write-Host "Available endpoints:" -ForegroundColor Yellow
Write-Host "  - API Docs (Swagger):           http://localhost:8000/docs" -ForegroundColor White
Write-Host "  - Generate Report:              POST http://localhost:8000/api/rapport/generate" -ForegroundColor White

