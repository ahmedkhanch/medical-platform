import json, os

doctors_file = "doctors.json"

existing = {}
if os.path.exists(doctors_file):
    with open(doctors_file, "r") as f:
        raw = json.load(f)
        if isinstance(raw, list):
            existing = {d["id"]: d for d in raw if "id" in d}
        else:
            existing = raw

# Add your doctor
existing["d93badda-e427-4dd3-a3ad-e8e8008b0071"] = {
    "id":         "d93badda-e427-4dd3-a3ad-e8e8008b0071",
    "first_name": "Test",
    "last_name":  "Doctor",
    "specialty":  "General",
    "phone":      "+21600000000",
    "email":      "doctor@test.tn",
}

with open(doctors_file, "w") as f:
    json.dump(list(existing.values()), f, indent=2)

print("✅ Doctor seeded")