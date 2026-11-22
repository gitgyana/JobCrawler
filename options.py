ROLES = [
    "Software Developer / Software Engineer", "Web Developer", "Frontend Developer",
    "Backend Developer", "Full Stack Developer", "Mobile App Developer / Android Developer / iOS Developer",
    "Data Analyst", "Data Scientist", "Data Engineer", "Machine Learning Engineer / AI Engineer",
    "DevOps Engineer", "Cloud Engineer", "QA Engineer / Test Engineer", "Automation Tester",
    "Cybersecurity Analyst", "Network Engineer", "System Administrator",
    "Database Administrator", "IT Support / Technical Support", "UI Designer / UX Designer",
    "Business Analyst", "Embedded Systems Engineer", "Game Developer",
    "Blockchain Developer", "Software Trainee / Graduate Engineer Trainee",
    "Associate Engineer", "IT Consultant", "SAP Consultant", "Salesforce Developer",
    "Site Reliability Engineer", "Technical Writer", "Technical Product Manager",
]
DEFAULT_ROLES = [
    "Software Developer / Software Engineer", "Web Developer", "Data Analyst",
    "QA Engineer / Test Engineer", "IT Support / Technical Support",
    "Software Trainee / Graduate Engineer Trainee",
]
EXPERIENCE = ["Fresher (0-1 yr)", "Internship", "1-3 years", "3-5 years", "5-10 years", "10+ years"]
DEFAULT_EXPERIENCE = ["Fresher (0-1 yr)"]
EXP_SYNONYMS = {
    "Fresher (0-1 yr)": ["fresher", "freshers", "entry level", "entry-level", "graduate", "trainee", "0-1 year", "campus", "0 years"],
    "Internship": ["intern", "internship"],
    "1-3 years": ["1-3 years", "1 to 3 years", "junior", "associate"],
    "3-5 years": ["3-5 years", "3 to 5 years", "mid level", "mid-level"],
    "5-10 years": ["5-10 years", "5+ years", "senior"],
    "10+ years": ["10+ years", "lead", "principal", "architect", "manager"],
}
EXP_QUERY = {"Fresher (0-1 yr)": "fresher", "Internship": "internship", "1-3 years": "1-3 years experience",
             "3-5 years": "3-5 years experience", "5-10 years": "senior", "10+ years": "lead"}
JOB_TYPES = ["Full-time", "Part-time", "Internship", "Contract", "Freelance", "Temporary"]
DEFAULT_JOB_TYPES = ["Full-time"]
WORK_MODES = ["On-site", "Remote", "Hybrid", "Work from home"]
COMPANY_TYPES = ["MNC", "Startup", "Product-based", "Service-based", "Government / PSU"]
EDUCATION = ["B.Tech / B.E.", "BCA", "B.Sc (CS/IT)", "MCA", "M.Tech / M.E.", "M.Sc (CS/IT)", "Diploma", "Any graduate"]
DEFAULT_EDUCATION = ["B.Tech / B.E.", "BCA", "B.Sc (CS/IT)", "MCA"]
SKILLS = [
    "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", ".NET", "Go", "Rust", "PHP",
    "React", "Angular", "Node.js", "Django", "Spring Boot", "SQL", "MongoDB", "AWS", "Azure",
    "GCP", "Docker", "Kubernetes", "Linux", "Selenium", "Power BI", "Excel", "Machine Learning",
    "Kotlin", "Swift", "Flutter",
]
POSTED_WITHIN = {"Any time": ("", 0), "Last 24 hours": ("d", 1), "Last 7 days": ("w", 7), "Last 30 days": ("m", 30)}

INDIA_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat",
    "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh",
    "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab",
    "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh",
    "Uttarakhand", "West Bengal", "Delhi", "Chandigarh", "Puducherry", "Jammu and Kashmir",
]
INDIA_CITIES = [
    "Bengaluru", "Hyderabad", "Pune", "Chennai", "Mumbai", "Delhi NCR", "Gurugram", "Noida",
    "Kolkata", "Ahmedabad", "Kochi", "Thiruvananthapuram", "Coimbatore", "Indore", "Jaipur",
    "Chandigarh", "Bhubaneswar", "Nagpur", "Lucknow", "Mysuru", "Visakhapatnam", "Vadodara",
    "Surat", "Mangaluru", "Patna", "Ranchi", "Guwahati", "Bhopal", "Nashik", "Remote (Pan India)",
]
LOCATION_ALIASES = {
    "bengaluru": ["bangalore", "bengaluru"], "delhi ncr": ["delhi", "new delhi", "gurgaon", "gurugram", "noida", "ghaziabad", "faridabad"],
    "gurugram": ["gurgaon", "gurugram"], "thiruvananthapuram": ["trivandrum", "thiruvananthapuram"],
    "mysuru": ["mysore", "mysuru"], "visakhapatnam": ["vizag", "visakhapatnam"], "mangaluru": ["mangalore", "mangaluru"],
    "kochi": ["cochin", "kochi", "ernakulam"], "vadodara": ["baroda", "vadodara"], "kolkata": ["calcutta", "kolkata"],
    "chennai": ["madras", "chennai"], "mumbai": ["bombay", "mumbai", "navi mumbai", "thane"],
    "remote (pan india)": ["remote", "work from home", "wfh", "pan india", "anywhere in india"],
}
