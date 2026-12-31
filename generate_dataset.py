#!/usr/bin/env python3
"""
APAAR-Connect -- FICTIONAL demonstration dataset generator and validator.

*** ALL DATA PRODUCED BY THIS SCRIPT IS FICTIONAL. ***
There are no real colleges, no real students and no genuine APAAR IDs here.
"simulated_apaar_id" values are random 12-digit numbers created for a prototype
only; they are NOT issued by, derived from, or registered with any government
system and must never be presented as genuine APAAR IDs.

Usage
-----
    python generate_dataset.py                 # generate + validate (writes next to this script)
    python generate_dataset.py --out ./out_dir # write somewhere else
    python generate_dataset.py --validate-only # only validate the CSVs already on disk

Standard library only (Python 3.8+). Fixed random seed => identical output every run.
Exit code is 0 when every check passes and 1 otherwise.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import random
import re
import sys
from collections import Counter
from pathlib import Path

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #
SEED = 20261027
ACADEMIC_YEAR = "2026-27"
ACADEMIC_START_YEAR = 2026
DATA_CLASS = "FICTIONAL_DEMO_DATA"
INSTITUTIONS_PER_STATE = 100
STUDENTS_PER_INSTITUTION = 10

STATES = [
    ("Tamil Nadu", "TN"),
    ("Kerala", "KL"),
    ("Andhra Pradesh", "AP"),
    ("Karnataka", "KA"),
    ("Telangana", "TG"),
]

OUT_INSTITUTIONS = "institutions.csv"
OUT_STUDENTS = "students.csv"
OUT_GOV = "government_admin_seed.csv"
OUT_COLLEGE_ADMIN = "college_admin_seed.csv"
OUT_COMPAT = "college_upload_compatible.csv"
OUTPUT_FILES = [OUT_INSTITUTIONS, OUT_STUDENTS, OUT_GOV, OUT_COLLEGE_ADMIN, OUT_COMPAT]

INST_COLS = [
    "institution_id", "institution_name", "state", "district", "institution_type",
    "institution_code", "academic_year", "institution_status", "data_classification",
]
STUDENT_COLS = [
    "simulated_apaar_id", "student_name", "admission_number", "academic_year",
    "roll_number", "registration_number", "degree", "department", "semester",
    "course_name", "institution_id", "college_name", "state", "phone_number",
    "gender", "date_of_birth", "enrolment_status", "enrolment_start_date",
    "enrolment_end_date", "seat_category", "data_classification",
]
# EXACT headers of the existing application's CSV upload -- do not change.
COMPAT_COLS = [
    "simulated_apaar_id", "institution", "programme", "academic_year",
    "enrolment_status", "enrolment_start_date", "enrolment_end_date", "seat_category",
]
GOV_COLS = [
    "username", "display_name", "role", "state_scope", "institution_id", "email",
    "account_status", "credential_setup", "data_classification",
]
COLLEGE_ADMIN_COLS = [
    "username", "display_name", "role", "state", "institution_id", "institution_name",
    "email", "account_status", "credential_setup", "data_classification",
]

# --------------------------------------------------------------------------- #
# Reference data (districts are real place names; everything else is invented)
# --------------------------------------------------------------------------- #
DISTRICTS = {
    "Tamil Nadu": [
        "Ariyalur", "Chengalpattu", "Chennai", "Coimbatore", "Cuddalore", "Dharmapuri",
        "Dindigul", "Erode", "Kallakurichi", "Kancheepuram", "Kanyakumari", "Karur",
        "Krishnagiri", "Madurai", "Mayiladuthurai", "Nagapattinam", "Namakkal", "Nilgiris",
        "Perambalur", "Pudukkottai", "Ramanathapuram", "Ranipet", "Salem", "Sivaganga",
        "Tenkasi", "Thanjavur", "Theni", "Thoothukudi", "Tiruchirappalli", "Tirunelveli",
        "Tirupathur", "Tiruppur", "Tiruvallur", "Tiruvannamalai", "Tiruvarur", "Vellore",
        "Viluppuram", "Virudhunagar",
    ],
    "Kerala": [
        "Thiruvananthapuram", "Kollam", "Pathanamthitta", "Alappuzha", "Kottayam", "Idukki",
        "Ernakulam", "Thrissur", "Palakkad", "Malappuram", "Kozhikode", "Wayanad", "Kannur",
        "Kasaragod",
    ],
    "Andhra Pradesh": [
        "Srikakulam", "Parvathipuram Manyam", "Vizianagaram", "Visakhapatnam",
        "Alluri Sitarama Raju", "Anakapalli", "Kakinada", "East Godavari", "Konaseema",
        "Eluru", "West Godavari", "NTR", "Krishna", "Palnadu", "Guntur", "Bapatla",
        "Prakasam", "Sri Potti Sriramulu Nellore", "Kurnool", "Nandyal", "Anantapur",
        "Sri Sathya Sai", "YSR Kadapa", "Annamayya", "Chittoor", "Tirupati",
    ],
    "Karnataka": [
        "Bagalkot", "Ballari", "Belagavi", "Bengaluru Urban", "Bengaluru Rural", "Bidar",
        "Chamarajanagar", "Chikkaballapur", "Chikkamagaluru", "Chitradurga",
        "Dakshina Kannada", "Davanagere", "Dharwad", "Gadag", "Hassan", "Haveri",
        "Kalaburagi", "Kodagu", "Kolar", "Koppal", "Mandya", "Mysuru", "Raichur",
        "Ramanagara", "Shivamogga", "Tumakuru", "Udupi", "Uttara Kannada", "Vijayanagara",
        "Vijayapura", "Yadgir",
    ],
    "Telangana": [
        "Adilabad", "Bhadradri Kothagudem", "Hanumakonda", "Hyderabad", "Jagtial", "Jangaon",
        "Jayashankar Bhupalpally", "Jogulamba Gadwal", "Kamareddy", "Karimnagar", "Khammam",
        "Kumuram Bheem Asifabad", "Mahabubabad", "Mahabubnagar", "Mancherial", "Medak",
        "Medchal-Malkajgiri", "Mulugu", "Nagarkurnool", "Nalgonda", "Narayanpet", "Nirmal",
        "Nizamabad", "Peddapalli", "Rajanna Sircilla", "Rangareddy", "Sangareddy", "Siddipet",
        "Suryapet", "Vikarabad", "Wanaparthy", "Warangal", "Yadadri Bhuvanagiri",
    ],
}

# 10 invented prefixes x 10 invented suffixes = exactly 100 unique stems per state.
STEMS = {
    "Tamil Nadu": (
        ["Thiru", "Kavi", "Nila", "Arul", "Ilam", "Mathi", "Pon", "Vel", "Kuyil", "Senthaz"],
        ["mozhi", "vanam", "nagar", "thara", "kodi", "malar", "oli", "chelvam", "valai", "kadal"],
    ),
    "Kerala": (
        ["Mala", "Chandra", "Hari", "Sree", "Vana", "Thara", "Amba", "Karu", "Jala", "Neela"],
        ["giri", "theeram", "puram", "kunnu", "vayal", "kayal", "mangalam", "thalam", "veedu", "nilayam"],
    ),
    "Andhra Pradesh": (
        ["Aruna", "Bhanu", "Chaitra", "Dhanya", "Gowri", "Hema", "Jaya", "Kiran", "Mohana", "Sarala"],
        ["palli", "peta", "vada", "cherla", "konda", "gunta", "puram", "kota", "varam", "pudi"],
    ),
    "Karnataka": (
        ["Sahya", "Kodava", "Bhima", "Netra", "Kapila", "Varada", "Tunga", "Shimsha", "Ranga", "Surabhi"],
        ["halli", "pura", "nadu", "giri", "kere", "kote", "betta", "gudda", "mane", "sandra"],
    ),
    "Telangana": (
        ["Manjira", "Musi", "Kinnera", "Peddi", "Raja", "Nallamala", "Godari", "Telu", "Sagara", "Bhuvana"],
        ["gadda", "vanam", "nagaram", "palem", "konda", "guda", "pet", "thanda", "kunta", "saradhi"],
    ),
}

# programme tuple: (degree, department, course_name, duration_years, entry_level)
# entry_level only controls the plausible age at admission: UG / PG / DIP
TYPE_DEFS = {
    "Engineering College": {
        "code": "ENG", "count": 30,
        "descriptors": ["College of Engineering and Technology", "Institute of Technology", "College of Engineering"],
        "programmes": [
            ("B.E.", "Computer Science and Engineering", "B.E. Computer Science and Engineering", 4, "UG"),
            ("B.E.", "Electronics and Communication Engineering", "B.E. Electronics and Communication Engineering", 4, "UG"),
            ("B.E.", "Mechanical Engineering", "B.E. Mechanical Engineering", 4, "UG"),
            ("B.E.", "Civil Engineering", "B.E. Civil Engineering", 4, "UG"),
            ("B.E.", "Electrical and Electronics Engineering", "B.E. Electrical and Electronics Engineering", 4, "UG"),
            ("B.Tech.", "Information Technology", "B.Tech. Information Technology", 4, "UG"),
            ("B.Tech.", "Artificial Intelligence and Data Science", "B.Tech. Artificial Intelligence and Data Science", 4, "UG"),
            ("B.Tech.", "Biotechnology", "B.Tech. Biotechnology", 4, "UG"),
        ],
    },
    "Arts and Science College": {
        "code": "ASC", "count": 30,
        "descriptors": ["Arts and Science College", "College of Arts and Science"],
        "programmes": [
            ("B.Sc.", "Computer Science", "B.Sc. Computer Science", 3, "UG"),
            ("B.Sc.", "Mathematics", "B.Sc. Mathematics", 3, "UG"),
            ("B.Sc.", "Physics", "B.Sc. Physics", 3, "UG"),
            ("B.Sc.", "Chemistry", "B.Sc. Chemistry", 3, "UG"),
            ("B.Sc.", "Zoology", "B.Sc. Zoology", 3, "UG"),
            ("B.Com.", "Commerce", "B.Com. Commerce", 3, "UG"),
            ("B.A.", "English", "B.A. English", 3, "UG"),
            ("B.A.", "Economics", "B.A. Economics", 3, "UG"),
            ("BCA", "Computer Applications", "Bachelor of Computer Applications", 3, "UG"),
        ],
    },
    "Management Institute": {
        "code": "MGT", "count": 8,
        "descriptors": ["Institute of Management Studies", "School of Business and Management"],
        "programmes": [
            ("MBA", "Finance", "MBA Finance", 2, "PG"),
            ("MBA", "Marketing", "MBA Marketing", 2, "PG"),
            ("MBA", "Human Resource Management", "MBA Human Resource Management", 2, "PG"),
            ("BBA", "Business Administration", "BBA Business Administration", 3, "UG"),
        ],
    },
    "Pharmacy College": {
        "code": "PHM", "count": 7,
        "descriptors": ["College of Pharmacy", "Institute of Pharmaceutical Sciences"],
        "programmes": [
            ("B.Pharm.", "Pharmaceutical Sciences", "B.Pharm. Pharmacy", 4, "UG"),
            ("M.Pharm.", "Pharmaceutics", "M.Pharm. Pharmaceutics", 2, "PG"),
            ("M.Pharm.", "Pharmacology", "M.Pharm. Pharmacology", 2, "PG"),
        ],
    },
    "Law College": {
        "code": "LAW", "count": 6,
        "descriptors": ["School of Law", "College of Law"],
        "programmes": [
            ("LL.B.", "Law", "LL.B. (3 Year)", 3, "PG"),
            ("B.A. LL.B.", "Law", "B.A. LL.B. (Hons.) 5 Year", 5, "UG"),
        ],
    },
    "Teacher Education College": {
        "code": "EDU", "count": 6,
        "descriptors": ["College of Education", "Teacher Training Institute"],
        "programmes": [
            ("B.Ed.", "Education", "B.Ed. Education", 2, "PG"),
            ("M.Ed.", "Education", "M.Ed. Education", 2, "PG"),
        ],
    },
    "Polytechnic College": {
        "code": "POL", "count": 8,
        "descriptors": ["Polytechnic College", "Institute of Polytechnic Studies"],
        "programmes": [
            ("Diploma", "Computer Engineering", "Diploma in Computer Engineering", 3, "DIP"),
            ("Diploma", "Mechanical Engineering", "Diploma in Mechanical Engineering", 3, "DIP"),
            ("Diploma", "Civil Engineering", "Diploma in Civil Engineering", 3, "DIP"),
            ("Diploma", "Electronics and Communication Engineering", "Diploma in Electronics and Communication Engineering", 3, "DIP"),
            ("Diploma", "Electrical and Electronics Engineering", "Diploma in Electrical and Electronics Engineering", 3, "DIP"),
        ],
    },
    "Nursing College": {
        "code": "NUR", "count": 5,
        "descriptors": ["College of Nursing", "Institute of Nursing Sciences"],
        "programmes": [
            ("B.Sc. Nursing", "Nursing", "B.Sc. Nursing", 4, "UG"),
        ],
    },
}

AGE_AT_ADMISSION = {"UG": (17, 19), "PG": (21, 25), "DIP": (16, 18)}

NAMES = {
    "Tamil Nadu": {
        "male": ["Arun", "Karthik", "Vignesh", "Surya", "Dinesh", "Harish", "Manoj", "Prakash", "Gokul", "Ramesh", "Sathish", "Naveen", "Bharath", "Yogesh", "Lokesh"],
        "female": ["Meena", "Kavya", "Divya", "Priya", "Harini", "Nandhini", "Sowmya", "Keerthana", "Swathi", "Anitha", "Janani", "Revathi", "Pavithra", "Deepika", "Mythili"],
        "surname": ["Murugan", "Selvam", "Rajan", "Pandian", "Kannan", "Subramani", "Natarajan", "Sundaram", "Velu", "Annamalai", "Ganesan", "Mohan", "Palani", "Chandran", "Raman"],
    },
    "Kerala": {
        "male": ["Anoop", "Arjun", "Vishnu", "Nikhil", "Akhil", "Sreejith", "Jithin", "Rahul", "Midhun", "Abhijith", "Sarath", "Anand", "Hari", "Gokul", "Vivek"],
        "female": ["Anjana", "Aswathy", "Devika", "Gayathri", "Neethu", "Parvathy", "Remya", "Sneha", "Athira", "Nimisha", "Aparna", "Revathy", "Sruthi", "Maya", "Fathima"],
        "surname": ["Nair", "Menon", "Pillai", "Varma", "Kurup", "Panicker", "Warrier", "Namboothiri", "Thomas", "Mathew", "Kurian", "Joseph", "Abraham", "Rahman", "Mohammed"],
    },
    "Andhra Pradesh": {
        "male": ["Ravi", "Venkat", "Srinivas", "Sai", "Teja", "Naresh", "Mahesh", "Pavan", "Harsha", "Kiran", "Rajesh", "Sandeep", "Vamsi", "Charan", "Ajay"],
        "female": ["Lakshmi", "Sravani", "Bhavana", "Swapna", "Madhavi", "Sirisha", "Anusha", "Harika", "Keerthi", "Vasavi", "Manasa", "Padmaja", "Sowjanya", "Tejaswi", "Prasanna"],
        "surname": ["Reddy", "Naidu", "Raju", "Chowdary", "Rao", "Varma", "Sastry", "Murthy", "Babu", "Kumar", "Prasad", "Yadav", "Goud", "Setty", "Chary"],
    },
    "Karnataka": {
        "male": ["Mahesh", "Manjunath", "Prakash", "Suresh", "Nagaraj", "Shivakumar", "Basavaraj", "Darshan", "Pradeep", "Chetan", "Yogesh", "Rakesh", "Kiran", "Vinay", "Santosh"],
        "female": ["Shilpa", "Pooja", "Ramya", "Chaitra", "Deepa", "Kavitha", "Spoorthi", "Meghana", "Sushma", "Anjali", "Bhavya", "Nayana", "Rashmi", "Shruthi", "Divya"],
        "surname": ["Gowda", "Shetty", "Hegde", "Patil", "Naik", "Bhat", "Kulkarni", "Desai", "Kamath", "Rao", "Hiremath", "Angadi", "Poojary", "Nayak", "Swamy"],
    },
    "Telangana": {
        "male": ["Srikanth", "Ramesh", "Anil", "Rakesh", "Karthik", "Naveen", "Praveen", "Mahender", "Shiva", "Nagender", "Ashok", "Vinod", "Raju", "Santosh", "Bharath"],
        "female": ["Swetha", "Sandhya", "Mounika", "Spandana", "Nikhitha", "Rajitha", "Shirisha", "Sowmya", "Pravallika", "Jyothi", "Aruna", "Divya", "Swathi", "Ramya", "Anitha"],
        "surname": ["Reddy", "Goud", "Rao", "Yadav", "Chary", "Mudiraj", "Naik", "Varma", "Kumar", "Sharma", "Patel", "Rathod", "Naidu", "Gupta", "Raju"],
    },
}
NEUTRAL_NAMES = ["Kiran", "Sasi", "Tara", "Ari", "Nila", "Sam"]

SEAT_CATEGORIES = ["General Merit", "OBC", "SC", "ST", "EWS", "Management Quota"]
SEAT_WEIGHTS = [45, 25, 15, 4, 6, 5]
STATUSES = ["Active", "On Leave", "Discontinued"]
STATUS_WEIGHTS = [92, 4, 4]
GENDERS = ["Female", "Male", "Other"]
GENDER_WEIGHTS = [49, 50, 1]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------- #
# Generation
# --------------------------------------------------------------------------- #
def dept_abbr(department: str) -> str:
    words = [w for w in department.split() if w.lower() != "and"]
    return "".join(w[0] for w in words).upper()[:4]


def build_institutions(rng: random.Random) -> list[dict]:
    institutions = []
    type_pool_template = []
    for tname, tdef in TYPE_DEFS.items():
        type_pool_template += [tname] * tdef["count"]
    assert len(type_pool_template) == INSTITUTIONS_PER_STATE

    for state, abbr in STATES:
        prefixes, suffixes = STEMS[state]
        stems = [p + s for p in prefixes for s in suffixes]
        assert len(stems) == INSTITUTIONS_PER_STATE
        rng.shuffle(stems)
        types = list(type_pool_template)
        rng.shuffle(types)
        for n, (stem, tname) in enumerate(zip(stems, types), start=1):
            tdef = TYPE_DEFS[tname]
            name = f"{stem} {rng.choice(tdef['descriptors'])}"
            status = rng.choices(["Active", "Provisional"], weights=[92, 8])[0]
            institutions.append({
                "institution_id": f"SIM-{abbr}-{n:03d}",
                "institution_name": name,
                "state": state,
                "district": rng.choice(DISTRICTS[state]),
                "institution_type": tname,
                "institution_code": f"FIC-{abbr}-{tdef['code']}-{n:03d}",
                "academic_year": ACADEMIC_YEAR,
                "institution_status": status,
                "data_classification": DATA_CLASS,
            })
    return institutions


def make_student_name(rng: random.Random, state: str, gender: str) -> str:
    pool = NAMES[state]
    surname = rng.choice(pool["surname"])
    if gender == "Female":
        first = rng.choice(pool["female"])
    elif gender == "Male":
        first = rng.choice(pool["male"])
    else:
        first = rng.choice(NEUTRAL_NAMES)
    return f"{first} {surname}"


def build_students(rng: random.Random, institutions: list[dict]) -> list[dict]:
    total = len(institutions) * STUDENTS_PER_INSTITUTION
    # Unique 10-digit tails; the 12-digit ID is "99" + tail. The "99" lead is only a
    # project convention to make simulated IDs easy to recognise -- it does NOT
    # guarantee that a value can never coincide with a real government-issued ID.
    tails = rng.sample(range(10 ** 10), total)
    used_phones: set[str] = set()
    students = []
    k = 0
    for inst_serial, inst in enumerate(institutions, start=1):
        tdef = TYPE_DEFS[inst["institution_type"]]
        state_abbr = inst["institution_id"].split("-")[1]
        for i in range(1, STUDENTS_PER_INSTITUTION + 1):
            degree, department, course, years, level = rng.choice(tdef["programmes"])
            max_sem = years * 2
            semester = rng.choice(list(range(1, max_sem, 2)))  # odd semesters (term starting 2026-27)
            adm_year = ACADEMIC_START_YEAR - (semester - 1) // 2
            start = dt.date(adm_year, rng.choice([6, 7, 8]), rng.randint(1, 28))
            end = dt.date(adm_year + years, 5, 31)
            lo, hi = AGE_AT_ADMISSION[level]
            dob = dt.date(adm_year - rng.randint(lo, hi), rng.randint(1, 12), rng.randint(1, 28))
            gender = rng.choices(GENDERS, weights=GENDER_WEIGHTS)[0]
            # Synthetic phone: 10 digits starting with 5. Indian mobile numbers start
            # with 6-9, so these cannot belong to a real subscriber.
            while True:
                phone = f"5{rng.randrange(10 ** 9):09d}"
                if phone not in used_phones:
                    used_phones.add(phone)
                    break
            yy = adm_year % 100
            abbr = dept_abbr(department)
            students.append({
                "simulated_apaar_id": f"99{tails[k]:010d}",
                "student_name": make_student_name(rng, inst["state"], gender),
                "admission_number": f"{inst['institution_code']}/{adm_year}/{i:03d}",
                "academic_year": ACADEMIC_YEAR,
                "roll_number": f"{yy:02d}{abbr}{i:03d}",
                "registration_number": f"R{yy:02d}{state_abbr}{inst_serial:03d}{i:03d}",
                "degree": degree,
                "department": department,
                "semester": str(semester),
                "course_name": course,
                "institution_id": inst["institution_id"],
                "college_name": inst["institution_name"],
                "state": inst["state"],
                "phone_number": phone,
                "gender": gender,
                "date_of_birth": dob.isoformat(),
                "enrolment_status": rng.choices(STATUSES, weights=STATUS_WEIGHTS)[0],
                "enrolment_start_date": start.isoformat(),
                "enrolment_end_date": end.isoformat(),
                "seat_category": rng.choices(SEAT_CATEGORIES, weights=SEAT_WEIGHTS)[0],
                "data_classification": DATA_CLASS,
            })
            k += 1
    return students


def build_compat(students: list[dict]) -> list[dict]:
    return [{
        "simulated_apaar_id": s["simulated_apaar_id"],
        "institution": s["college_name"],
        "programme": s["course_name"],
        "academic_year": s["academic_year"],
        "enrolment_status": s["enrolment_status"],
        "enrolment_start_date": s["enrolment_start_date"],
        "enrolment_end_date": s["enrolment_end_date"],
        "seat_category": s["seat_category"],
    } for s in students]


def build_admin_seeds(institutions: list[dict]) -> tuple[list[dict], list[dict]]:
    gov = [{
        "username": "gov_admin_demo",
        "display_name": "Demo Government Admin (Fictional)",
        "role": "government_admin",
        "state_scope": "ALL",
        "institution_id": "",
        "email": "gov.admin@apaar-demo.example",
        "account_status": "pending_activation",
        "credential_setup": "SET_AT_IMPORT_TIME",
        "data_classification": DATA_CLASS,
    }]
    college = []
    for state, abbr in STATES:
        inst = next(i for i in institutions if i["state"] == state and i["institution_status"] == "Active")
        college.append({
            "username": f"college_admin_{abbr.lower()}_demo",
            "display_name": f"Demo College Admin {abbr} (Fictional)",
            "role": "college_admin",
            "state": state,
            "institution_id": inst["institution_id"],
            "institution_name": inst["institution_name"],
            "email": f"college.admin.{abbr.lower()}@apaar-demo.example",
            "account_status": "pending_activation",
            "credential_setup": "SET_AT_IMPORT_TIME",
            "data_classification": DATA_CLASS,
        })
    return gov, college


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def generate(out_dir: Path) -> None:
    rng = random.Random(SEED)
    institutions = build_institutions(rng)
    students = build_students(rng, institutions)
    gov, college = build_admin_seeds(institutions)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(out_dir / OUT_INSTITUTIONS, INST_COLS, institutions)
    write_csv(out_dir / OUT_STUDENTS, STUDENT_COLS, students)
    write_csv(out_dir / OUT_GOV, GOV_COLS, gov)
    write_csv(out_dir / OUT_COLLEGE_ADMIN, COLLEGE_ADMIN_COLS, college)
    write_csv(out_dir / OUT_COMPAT, COMPAT_COLS, build_compat(students))


# --------------------------------------------------------------------------- #
# Validation (always re-reads the CSV files from disk)
# --------------------------------------------------------------------------- #
def read_csv(path: Path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def valid_date(value: str) -> bool:
    if not DATE_RE.match(value or ""):
        return False
    try:
        dt.date.fromisoformat(value)
        return True
    except ValueError:
        return False


def validate(out_dir: Path, quiet: bool = False):
    """Return (ok, report). Prints a summary unless quiet=True."""
    errors: list[str] = []
    report: dict = {}

    def say(msg: str = "") -> None:
        if not quiet:
            print(msg)

    missing_files = [n for n in OUTPUT_FILES if not (out_dir / n).is_file()]
    if missing_files:
        msg = "Missing output file(s): " + ", ".join(missing_files)
        say("VALIDATION FAILED: " + msg)
        return False, {"errors": [msg]}

    ih, inst = read_csv(out_dir / OUT_INSTITUTIONS)
    sh, stu = read_csv(out_dir / OUT_STUDENTS)
    ch, compat = read_csv(out_dir / OUT_COMPAT)
    gh, gov = read_csv(out_dir / OUT_GOV)
    ah, cadm = read_csv(out_dir / OUT_COLLEGE_ADMIN)

    # ---- headers
    for label, got, want in [
        (OUT_INSTITUTIONS, ih, INST_COLS), (OUT_STUDENTS, sh, STUDENT_COLS),
        (OUT_COMPAT, ch, COMPAT_COLS), (OUT_GOV, gh, GOV_COLS), (OUT_COLLEGE_ADMIN, ah, COLLEGE_ADMIN_COLS),
    ]:
        if got != want:
            errors.append(f"{label}: header mismatch. expected {want} got {got}")
    report["compat_headers_exact"] = (ch == COMPAT_COLS)

    # ---- institutions
    report["institution_count"] = len(inst)
    if len(inst) != 500:
        errors.append(f"expected 500 institutions, found {len(inst)}")
    state_counts = Counter(r["state"] for r in inst)
    report["institutions_per_state"] = {s: state_counts.get(s, 0) for s, _ in STATES}
    for s, _ in STATES:
        if state_counts.get(s, 0) != INSTITUTIONS_PER_STATE:
            errors.append(f"state {s}: expected {INSTITUTIONS_PER_STATE} institutions, found {state_counts.get(s, 0)}")
    extra_states = set(state_counts) - {s for s, _ in STATES}
    if extra_states:
        errors.append(f"unexpected states: {sorted(extra_states)}")

    ids = [r["institution_id"] for r in inst]
    codes = [r["institution_code"] for r in inst]
    names = [r["institution_name"] for r in inst]
    report["duplicate_institution_ids"] = len(ids) - len(set(ids))
    report["duplicate_institution_codes"] = len(codes) - len(set(codes))
    report["duplicate_institution_names"] = len(names) - len(set(names))
    for key in ("duplicate_institution_ids", "duplicate_institution_codes", "duplicate_institution_names"):
        if report[key]:
            errors.append(f"{key} = {report[key]}")

    missing_required = 0
    for r in inst:
        missing_required += sum(1 for c in INST_COLS if not (r.get(c) or "").strip())
    for r in stu:
        missing_required += sum(1 for c in STUDENT_COLS if not (r.get(c) or "").strip())
    report["missing_required_fields"] = missing_required
    if missing_required:
        errors.append(f"missing required fields: {missing_required}")

    for r in inst:
        if r["academic_year"] != ACADEMIC_YEAR:
            errors.append(f"{r['institution_id']}: academic_year {r['academic_year']!r}")
        if r["data_classification"] != DATA_CLASS:
            errors.append(f"{r['institution_id']}: missing fictional-data marker")

    # ---- students
    report["student_count"] = len(stu)
    if len(stu) != 5000:
        errors.append(f"expected 5000 students, found {len(stu)}")
    apaar = [r["simulated_apaar_id"] for r in stu]
    report["duplicate_apaar_ids"] = len(apaar) - len(set(apaar))
    if report["duplicate_apaar_ids"]:
        errors.append(f"duplicate simulated APAAR IDs: {report['duplicate_apaar_ids']}")
    bad_fmt = [a for a in apaar if not re.fullmatch(r"\d{12}", a or "")]
    report["bad_apaar_format"] = len(bad_fmt)
    if bad_fmt:
        errors.append(f"{len(bad_fmt)} simulated APAAR IDs are not 12 digits")

    per_inst = Counter(r["institution_id"] for r in stu)
    report["students_per_institution_min"] = min(per_inst.values()) if per_inst else 0
    report["students_per_institution_max"] = max(per_inst.values()) if per_inst else 0
    bad_counts = [i for i in ids if per_inst.get(i, 0) != STUDENTS_PER_INSTITUTION]
    report["institutions_without_exactly_10_students"] = len(bad_counts)
    if bad_counts:
        errors.append(f"{len(bad_counts)} institutions do not have exactly {STUDENTS_PER_INSTITUTION} students")

    inst_by_id = {r["institution_id"]: r for r in inst}
    ref_errors = 0
    for r in stu:
        parent = inst_by_id.get(r["institution_id"])
        if parent is None or parent["institution_name"] != r["college_name"] or parent["state"] != r["state"]:
            ref_errors += 1
    report["invalid_institution_references"] = ref_errors
    report["all_institution_references_valid"] = (ref_errors == 0)
    if ref_errors:
        errors.append(f"{ref_errors} students have an invalid institution reference / name / state")

    invalid_dates = 0
    order_errors = 0
    for r in stu:
        for c in ("date_of_birth", "enrolment_start_date", "enrolment_end_date"):
            if not valid_date(r[c]):
                invalid_dates += 1
        if valid_date(r["enrolment_start_date"]) and valid_date(r["enrolment_end_date"]):
            if r["enrolment_end_date"] <= r["enrolment_start_date"]:
                order_errors += 1
        if valid_date(r["date_of_birth"]) and valid_date(r["enrolment_start_date"]):
            if r["date_of_birth"] >= r["enrolment_start_date"]:
                order_errors += 1
    report["invalid_dates"] = invalid_dates
    report["date_order_errors"] = order_errors
    if invalid_dates:
        errors.append(f"invalid dates: {invalid_dates}")
    if order_errors:
        errors.append(f"date ordering errors: {order_errors}")

    sem_bad = sum(1 for r in stu if not re.fullmatch(r"[1-9]\d*", r["semester"] or ""))
    ay_bad = sum(1 for r in stu if r["academic_year"] != ACADEMIC_YEAR)
    phone_bad = sum(1 for r in stu if not re.fullmatch(r"5\d{9}", r["phone_number"] or ""))
    marker_bad = sum(1 for r in stu if r["data_classification"] != DATA_CLASS)
    report["invalid_semesters"] = sem_bad
    for label, n in [("invalid semesters", sem_bad), ("wrong academic_year", ay_bad),
                     ("non-synthetic phone format", phone_bad), ("missing fictional-data marker", marker_bad)]:
        if n:
            errors.append(f"{label}: {n}")

    dup_within = 0
    for field in ("admission_number", "roll_number", "registration_number"):
        seen = set()
        for r in stu:
            key = (r["institution_id"], r[field])
            if key in seen:
                dup_within += 1
            seen.add(key)
    report["duplicate_numbers_within_institution"] = dup_within
    if dup_within:
        errors.append(f"duplicate admission/roll/registration numbers within an institution: {dup_within}")

    # ---- compatible upload file
    report["compat_row_count"] = len(compat)
    if ch != COMPAT_COLS:
        errors.append(f"{OUT_COMPAT}: headers are not EXACTLY {','.join(COMPAT_COLS)}")
    if len(compat) != 5000:
        errors.append(f"{OUT_COMPAT}: expected 5000 rows, found {len(compat)}")
    compat_mismatch = 0
    if len(compat) == len(stu):
        for c, s in zip(compat, stu):
            expected = {
                "simulated_apaar_id": s["simulated_apaar_id"], "institution": s["college_name"],
                "programme": s["course_name"], "academic_year": s["academic_year"],
                "enrolment_status": s["enrolment_status"], "enrolment_start_date": s["enrolment_start_date"],
                "enrolment_end_date": s["enrolment_end_date"], "seat_category": s["seat_category"],
            }
            if c != expected:
                compat_mismatch += 1
    else:
        compat_mismatch = abs(len(compat) - len(stu))
    report["compat_rows_not_matching_students"] = compat_mismatch
    if compat_mismatch:
        errors.append(f"{OUT_COMPAT}: {compat_mismatch} rows do not match students.csv")

    # ---- admin seeds
    if len(gov) != 1 or gov[0].get("role") != "government_admin":
        errors.append(f"{OUT_GOV}: expected exactly one government_admin row")
    if len(cadm) < 5:
        errors.append(f"{OUT_COLLEGE_ADMIN}: need at least 5 rows, found {len(cadm)}")
    admin_states = {r["state"] for r in cadm}
    if admin_states != {s for s, _ in STATES}:
        errors.append(f"{OUT_COLLEGE_ADMIN}: every state needs a college admin")
    for r in cadm:
        parent = inst_by_id.get(r["institution_id"])
        if parent is None or parent["state"] != r["state"] or parent["institution_name"] != r["institution_name"]:
            errors.append(f"{OUT_COLLEGE_ADMIN}: {r['username']} links to an invalid institution")
    for label, header in [(OUT_GOV, gh), (OUT_COLLEGE_ADMIN, ah)]:
        for col in header:
            if "password" in col.lower() or "hash" in col.lower() or "secret" in col.lower():
                errors.append(f"{label}: forbidden credential-like column {col!r}")

    report["errors"] = errors
    ok = not errors

    # ---- summary
    say("=" * 66)
    say("APAAR-Connect FICTIONAL dataset -- validation summary")
    say("=" * 66)
    say(f"Institutions (expected 500)       : {report['institution_count']}")
    for s, _ in STATES:
        say(f"  {s:<16}(expected 100)      : {report['institutions_per_state'][s]}")
    say(f"Students (expected 5000)          : {report['student_count']}")
    say(f"Students per institution (min/max): {report['students_per_institution_min']} / {report['students_per_institution_max']}")
    say(f"Institutions without exactly 10   : {report['institutions_without_exactly_10_students']}")
    say(f"Duplicate institution IDs         : {report['duplicate_institution_ids']}")
    say(f"Duplicate institution codes       : {report['duplicate_institution_codes']}")
    say(f"Duplicate institution names       : {report['duplicate_institution_names']}")
    say(f"Duplicate simulated APAAR IDs     : {report['duplicate_apaar_ids']}")
    say(f"APAAR IDs not 12 digits           : {report['bad_apaar_format']}")
    say(f"Invalid dates                     : {report['invalid_dates']}")
    say(f"Date ordering errors              : {report['date_order_errors']}")
    say(f"Missing required fields           : {report['missing_required_fields']}")
    say(f"Duplicate numbers in institution  : {report['duplicate_numbers_within_institution']}")
    say(f"All institution references valid  : {report['all_institution_references_valid']}")
    say(f"Compatible CSV headers exact      : {report['compat_headers_exact']}")
    say(f"Compatible CSV rows               : {report['compat_row_count']}")
    say(f"Compatible rows != students.csv   : {report['compat_rows_not_matching_students']}")
    say("-" * 66)
    if ok:
        say("RESULT: ALL CHECKS PASSED")
    else:
        say(f"RESULT: {len(errors)} CHECK(S) FAILED")
        for e in errors[:50]:
            say("  - " + e)
    say("Reminder: all data is fictional; simulated_apaar_id values are NOT genuine APAAR IDs.")
    return ok, report


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate and validate the fictional APAAR-Connect dataset.")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent),
                        help="output directory (default: the folder containing this script)")
    parser.add_argument("--validate-only", action="store_true", help="skip generation; validate existing CSVs")
    args = parser.parse_args()
    out_dir = Path(args.out).resolve()

    if not args.validate_only:
        generate(out_dir)
        print(f"Generated dataset (seed={SEED}) in {out_dir}")
        for n in OUTPUT_FILES:
            print(f"  wrote {n}")
    ok, _ = validate(out_dir)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
