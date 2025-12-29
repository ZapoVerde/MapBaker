"""
@file scripts/generate_static_layout.py
@stamp 2025-12-24T04:00:00Z
@architectural-role Tooling (Generator)
@description Generates the authoritative 'strategic_layout.json' based on a hardcoded list of real-world towns and roles. Converts Lat/Lon to Game Space Coordinates.
@contract
  assertions:
    purity: pure
    state_ownership: none
    external_io: [file_write]

python scripts/generate_static_layout.py
"""

import json
import math
import os

# --- Constants ---
# Theatre Origin (Must match krasnovia_gap definition)
ORIGIN_LAT = 48.50
ORIGIN_LON = -122.22

EARTH_RADIUS = 6378137.0
ORIGIN_SHIFT = 2.0 * math.pi * EARTH_RADIUS / 2.0

# Supply Configs
CONF_HQ = { "supply": 10000, "maxSupply": 50000 }
CONF_LOG = { "supply": 2000, "maxSupply": 10000 }
CONF_FRONT = { "supply": 0, "maxSupply": 2000 }

# --- Town Definitions ---
# Structure: [Name, Lat, Lon, Role, Faction, Config]
# Faction 1 = Green (South), Faction 2 = Red (North)
# Role: BASE (Spawns units/Logistics), OBJECTIVE (Frontline Target)

TOWNS = [
    # --- GREEN (Faction 1 - South) ---
    # Main HQ
    ("North Marysville", 48.082, -122.170, "BASE", 1, CONF_HQ),
    
    # Mid Bases (Logistics)
    ("Rowan",            48.260, -122.020, "BASE", 1, CONF_LOG), # Approx location near Robe/Granite Falls
    ("Arlington",        48.199, -122.126, "BASE", 1, CONF_LOG),
    ("Smokey Point",     48.140, -122.190, "BASE", 1, CONF_LOG),
    
    # Frontline
    ("Stanwood",         48.241, -122.370, "OBJECTIVE", 1, CONF_FRONT),
    ("Sunday Lake",      48.235, -122.240, "OBJECTIVE", 1, CONF_FRONT),
    ("Bryant",           48.280, -122.160, "OBJECTIVE", 1, CONF_FRONT),
    ("Mansford",         48.350, -121.550, "OBJECTIVE", 1, CONF_FRONT),
    ("Pilchuck",         48.330, -122.050, "OBJECTIVE", 1, CONF_FRONT),

    # --- RED (Faction 2 - North) ---
    # Main HQ
    ("Bellingham",       48.752, -122.478, "BASE", 2, CONF_HQ),
    
    # Mid Bases
    ("Blanchard",        48.620, -122.420, "BASE", 2, CONF_LOG),
    ("Prairie",          48.600, -122.300, "BASE", 2, CONF_LOG),
    ("Alger",            48.650, -122.340, "BASE", 2, CONF_LOG),
    
    # Frontline
    ("Leary",            48.570, -122.450, "OBJECTIVE", 2, CONF_FRONT), # Near Edison
    ("Allen",            48.550, -122.430, "OBJECTIVE", 2, CONF_FRONT),
    ("Belfast",          48.570, -122.350, "OBJECTIVE", 2, CONF_FRONT),
    ("Hoogdal",          48.550, -122.250, "OBJECTIVE", 2, CONF_FRONT),
    ("Lyman",            48.525, -122.060, "OBJECTIVE", 2, CONF_FRONT),
]

# --- Math Helpers ---

def latlon_to_mercator(lat, lon):
    mx = lon * ORIGIN_SHIFT / 180.0
    my = math.log(math.tan((90 + lat) * math.pi / 360.0)) / (math.pi / 180.0)
    my = my * ORIGIN_SHIFT / 180.0
    return mx, my

def project_to_game(lat, lon, origin_mx, origin_my, cos_lat):
    mx, my = latlon_to_mercator(lat, lon)
    # Game X = Delta East * scale
    dx = (mx - origin_mx) * cos_lat
    # Game Z (South) = Delta North * scale * -1 (because Game Z+ is South)
    dy = (my - origin_my) * cos_lat
    return dx, -dy 

def main():
    print(f"Generating Strategic Layout for Krasnovia Gap...")
    print(f"Origin: {ORIGIN_LAT}, {ORIGIN_LON}")

    origin_mx, origin_my = latlon_to_mercator(ORIGIN_LAT, ORIGIN_LON)
    cos_lat = math.cos(math.radians(ORIGIN_LAT))
    
    nodes = []
    
    for idx, (name, lat, lon, role, faction, config) in enumerate(TOWNS):
        x, y = project_to_game(lat, lon, origin_mx, origin_my, cos_lat)
        
        node_id = name.lower().replace(" ", "_")
        
        nodes.append({
            "id": node_id,
            "name": name,
            "role": role,
            "faction": faction,
            "x": round(x, 1),
            "y": round(y, 1), # Game Z
            "supply": config["supply"],
            "maxSupply": config["maxSupply"],
            "deliveryCount": 0
        })
        
        print(f"   + {name:15} -> {x:8.0f}, {y:8.0f} ({role})")

    # Output
    out_path = os.path.join("public", "assets", "theatres", "krasnovia_gap", "strategic_layout.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    
    with open(out_path, 'w') as f:
        json.dump(nodes, f, indent=2)
        
    print(f"\n✨ Layout written to {out_path}")

if __name__ == "__main__":
    main()