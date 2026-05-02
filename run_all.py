import subprocess
import os
import sys
import time

# Get the path to the virtual environment python executable
venv_python = os.path.join(os.path.dirname(__file__), ".venv", "Scripts", "python.exe")

commands = [
    f'"{venv_python}" -m uvicorn backend.app:app --host 0.0.0.0 --port 8000 --reload',
    f'"{venv_python}" assistant_ia/main_assistant.py',
    f'"{venv_python}" agents/appointmentAgent/main.py',
    f'"{venv_python}" agents/patientAgent/main.py',
    f'"{venv_python}" agents/emergencyAgent/main.py',
    f'"{venv_python}" agents/sfaxDirectoryAgent/main.py',
    # rapportAgent is run separately due to torch/multiprocessing compatibility
    # f'"{venv_python}" agents/rapportAgent/main.py',
]

processes = []

# Get the workspace directory
workspace_dir = os.path.dirname(__file__)

print("🚀 Starting MediSfax services in parallel mode...")
print(f"   Total processes: {len(commands)}")
print("")

for i, cmd in enumerate(commands, 1):
    service_name = cmd.split('"')[-1].split('/')[-1].replace('.py', '')
    print(f"   [{i}/{len(commands)}] Starting {service_name}...")
    p = subprocess.Popen(cmd, shell=True, cwd=workspace_dir)
    processes.append(p)
    time.sleep(1)  # Stagger starts to reduce resource contention

print("")
print("✅ All services started! Monitoring processes...")
print("")

try:
    # Keep script running and monitor processes
    while True:
        time.sleep(5)
        # Check if any process has died
        for i, p in enumerate(processes):
            if p.poll() is not None:
                print(f"⚠️ Process {i} exited with code {p.returncode}")
except KeyboardInterrupt:
    print("\n🛑 Stopping all services...")
    for p in processes:
        try:
            p.terminate()
        except:
            pass
    sys.exit(0)