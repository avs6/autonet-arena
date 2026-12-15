"""Place names and coordinates used to make a generated topology readable."""

CITIES = {
    "dallas": {
        "region": "Dallas–Fort Worth lab",
        "core": ("Dallas core", 32.7767, -96.7970),
        "areas": [
            ("Farmers Branch", 32.9265, -96.8961),
            ("Las Colinas", 32.8900, -96.9450),
            ("Richardson", 32.9483, -96.7299),
            ("Plano", 33.0198, -96.6989),
            ("Garland", 32.9126, -96.6389),
            ("Oak Cliff", 32.7290, -96.8430),
        ],
    },
}

# gNodeBs in one C-RAN area are named and placed by sector.
SECTORS = [("North", 0.018, 0.0), ("South", -0.018, 0.0), ("East", 0.0, 0.022),
           ("West", 0.0, -0.022), ("Central", 0.004, 0.004), ("Park", -0.010, 0.014)]
