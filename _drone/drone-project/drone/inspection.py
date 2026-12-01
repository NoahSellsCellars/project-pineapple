
"""
AgriFlight farm inspection report.

Reads the farm hierarchy returned by the Java API and
organizes individual farm assets into inspection categories.
"""

def _walk_farm(node, ancestors=None):
    if ancestors is None:
        ancestors = []

    if not isinstance(node, dict):
        return

    name = str(node.get("name", ""))
    current_ancestors = ancestors + [name]

    if node.get("type") == "item":
        yield {
            "id": node.get("id"),
            "name": name,
            "x": node.get("x"),
            "y": node.get("y"),
            "length": node.get("length"),
            "width": node.get("width"),
            "price": node.get("price"),
            "ancestors": ancestors,
        }

    for child in node.get("children", []):
        yield from _walk_farm(child, current_ancestors)


def inspect_farm(farm):
    if not isinstance(farm, dict):
        raise ValueError("Invalid farm data received from Java.")

    livestock = []
    crops = []
    other_assets = []

    for item in _walk_farm(farm):
        name = item["name"].lower()
        parents = " ".join(item["ancestors"]).lower()

        if (
            "livestock" in parents
            or any(animal in name for animal in (
                "cow", "cattle", "sheep", "pig",
                "horse", "goat", "chicken"
            ))
        ):
            livestock.append(item)

        elif "crop" in name or "soy" in name or "crop" in parents:
            crops.append(item)

        else:
            other_assets.append(item)

    return {
        "livestock": livestock,
        "crops": crops,
        "other_assets": other_assets,
    }


def print_inspection_report(farm):
    results = inspect_farm(farm)

    print("\n" + "=" * 48)
    print("          AGRIFLIGHT INSPECTION REPORT")
    print("=" * 48)

    def print_section(title, items):
        print(f"\n{title}")
        print("-" * 48)

        if not items:
            print("No matching assets found.")
            return

        for item in items:
            print(
                f"ID: {item['id']} | "
                f"Name: {item['name']}"
            )
            print(
                f"Location: x={item['x']}, y={item['y']}"
            )
            print(
                f"Dimensions: "
                f"{item['length']} x {item['width']}"
            )
            print(f"Price: ${item['price']}")
            print()

    print_section("LIVESTOCK", results["livestock"])
    print_section("CROPS", results["crops"])
    print_section("OTHER FARM ASSETS", results["other_assets"])

    total = sum(len(items) for items in results.values())

    print("=" * 48)
    print(f"Total farm assets inspected: {total}")
    print("Farm data inspection complete.")
    print("=" * 48)

    return results

def inspection_category_at(farm, x, y, tolerance=1.0):
    """Identify whether a waypoint is an inspection destination."""

    def walk(node):
        if not isinstance(node, dict):
            return

        name = str(node.get("name", "")).lower()

        try:
            center_x = float(node["x"]) + float(node["length"]) / 2
            center_y = float(node["y"]) + float(node["width"]) / 2

            if (
                abs(center_x - x) <= tolerance
                and abs(center_y - y) <= tolerance
            ):
                if "livestock" in name:
                    return "livestock"

                if "crop" in name or "soy" in name:
                    return "crops"

        except (KeyError, TypeError, ValueError):
            pass

        for child in node.get("children", []):
            result = walk(child)
            if result:
                return result

        return None

    return walk(farm)


def print_category_report(farm, category):
    results = inspect_farm(farm)
    items = results.get(category, [])

    title = category.upper()

    print("\n" + "=" * 48)
    print(f"       AGRIFLIGHT {title} INSPECTION REPORT")
    print("=" * 48)

    if not items:
        print("No matching assets found.")
    else:
        for item in items:
            print(f"\nID: {item['id']} | Name: {item['name']}")
            print(f"Location: x={item['x']}, y={item['y']}")
            print(
                f"Dimensions: {item['length']} x {item['width']}"
            )
            print(f"Price: ${item['price']}")

    print("\nInspection destination reached.")
    print("=" * 48)
