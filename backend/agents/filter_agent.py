# FOR THIS AGENT, WE NEED TO FILTER THROUGH THE data/listing.json
# Use temp values, for exampple #1300, find all houses that have price less than or equal to 1300 
import json
from pathlib import Path
import sys

#compute project root (Final Project) from this file location
PROJECT_ROOT = Path(file).resolve().parents[2]
DEFAULT_INPUT = PROJECT_ROOT / "data" / "listings.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "affordable_listings.json"

# New function: This will get the location value from the listing, and find the distance
# between the listing and a given location (MU UC DAVIS) --> See if google maps API works for this
# Make this into a function tool
def filter_and_save_listings(input_file, output_file, price_limit):
    input_path = Path(input_file)

    # fallback to project data file if the given path does not exist
    if not input_path.exists():
        print(f"Input file not found: {input_path}", file=sys.stderr)
        print(f"Trying default: {DEFAULT_INPUT}", file=sys.stderr)
        if DEFAULT_INPUT.exists():
            input_path = DEFAULT_INPUT
        else:
            raise FileNotFoundError(
                f"Could not find {input_file} or {DEFAULT_INPUT}"
            )

    # load the data from my JSON file
    with open(input_path, "r") as f:
        listings = json.load(f)

    # Filter through the listings
    filtered_listings = []
    for house in listings:
        house_price = house.get("price", float("inf"))
        if house_price < price_limit:
            filtered_listings.append(house)

    output_path = Path(output_file)

    # ensure parent directory exists
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Write out using standard 4-space indentation
    with open(output_path, "w") as f:
        json.dump(filtered_listings, f, indent=4)

    return filtered_listings


# --- How to use it ---
local_path = DEFAULT_INPUT
export_path = DEFAULT_OUTPUT
my_budget = 1000

# Run the function
budget_houses = filter_and_save_listings(local_path, export_path, my_budget)

print(f"Successfully processed! Saved {len(budget_houses)} homes to {export_path}")