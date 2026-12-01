
"""
AgriFlight farm inspection report.

Reads the farm hierarchy returned by the Java API.

Supports:
- Building-by-building inspection.
- Recursive inspection of nested containers and items.
- Immediate per-building reporting.
- Existing livestock, crop, and asset classification.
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
            "type": node.get("type"),
            "x": node.get("x"),
            "y": node.get("y"),
            "length": node.get("length"),
            "width": node.get("width"),
            "price": node.get("price"),
            "ancestors": ancestors,
        }

    for child in node.get("children", []):
        yield from _walk_farm(child, current_ancestors)


def get_inspection_buildings(farm):
    """
    Return top-level farm buildings, excluding Command Center.

    The Farm's immediate container children are treated as buildings.
    Nested containers are considered contents of their parent building.
    """

    if not isinstance(farm, dict):
        raise ValueError("Invalid farm data received from Java.")

    buildings = []

    for child in farm.get("children", []):
        if not isinstance(child, dict):
            continue

        if child.get("type") != "container":
            continue

        name = str(child.get("name", "")).strip()

        if name.lower() == "command center":
            continue

        buildings.append(child)

    return buildings


def _walk_building_contents(node, ancestors=None):
    """
    Recursively return every descendant inside a building.

    Includes both containers and individual items.
    Does not include the building itself.
    """

    if ancestors is None:
        ancestors = []

    if not isinstance(node, dict):
        return

    for child in node.get("children", []):
        if not isinstance(child, dict):
            continue

        name = str(child.get("name", ""))

        content = {
            "id": child.get("id"),
            "name": name,
            "type": child.get("type"),
            "x": child.get("x"),
            "y": child.get("y"),
            "length": child.get("length"),
            "width": child.get("width"),
            "height": child.get("height"),
            "price": child.get("price"),
            "totalPrice": child.get("totalPrice"),
            "ancestors": ancestors + [str(node.get("name", ""))],
        }

        yield content

        yield from _walk_building_contents(
            child,
            ancestors + [str(node.get("name", ""))]
        )


def inspect_building(building):
    """
    Inspect one building and return all its contents.
    """

    if not isinstance(building, dict):
        raise ValueError("Invalid building data.")

    if building.get("type") != "container":
        raise ValueError("Inspection target must be a container.")

    contents = list(_walk_building_contents(building))

    return {
        "buildingId": building.get("id"),
        "buildingName": str(building.get("name", "")),
        "status": "inspected",
        "contents": contents,
        "contentCount": len(contents),
    }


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


def print_building_report(report):
    """
    Print the inspection results for one building.
    """

    print("\n" + "=" * 56)
    print(f"       BUILDING INSPECTION: {report['buildingName']}")
    print("=" * 56)

    contents = report["contents"]

    if not contents:
        print("No contents found in this building.")
    else:
        for item in contents:
            print(
                f"\nID: {item['id']} | "
                f"Name: {item['name']} | "
                f"Type: {item['type']}"
            )

            if item["x"] is not None and item["y"] is not None:
                print(f"Location: x={item['x']}, y={item['y']}")

            print(
                f"Dimensions: "
                f"{item['length']} x {item['width']}"
            )

    print("\n" + "-" * 56)
    print(f"Total contents found: {report['contentCount']}")
    print("Building inspection complete.")
    print("=" * 56)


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

    def walk(node, ancestors=None):
        if not isinstance(node, dict):
            return None

        if ancestors is None:
            ancestors = []

        name = str(node.get("name", "")).lower()
        parents = " ".join(ancestors).lower()

        try:
            center_x = float(node["x"]) + float(node["length"]) / 2
            center_y = float(node["y"]) + float(node["width"]) / 2

            if (
                abs(center_x - x) <= tolerance
                and abs(center_y - y) <= tolerance
            ):
                if "livestock" in name or "livestock" in parents:
                    return "livestock"

                if (
                    "crop" in name
                    or "soy" in name
                    or "crop" in parents
                ):
                    return "crops"

        except (KeyError, TypeError, ValueError):
            pass

        for child in node.get("children", []):
            result = walk(child, ancestors + [name])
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
