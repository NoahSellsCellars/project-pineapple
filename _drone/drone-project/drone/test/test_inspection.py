import unittest

from drone.inspection import (
    get_inspection_buildings,
    inspect_building,
)


class InspectionTests(unittest.TestCase):

    def setUp(self):
        self.farm = {
            "name": "Farm",
            "type": "container",
            "children": [
                {
                    "id": "command",
                    "name": "Command Center",
                    "type": "container",
                    "children": [],
                },
                {
                    "id": "barn",
                    "name": "Barn",
                    "type": "container",
                    "children": [
                        {
                            "id": "pen",
                            "name": "Animal Pen",
                            "type": "container",
                            "children": [
                                {
                                    "id": "cow",
                                    "name": "Cow",
                                    "type": "item",
                                    "children": [],
                                }
                            ],
                        },
                        {
                            "id": "feed",
                            "name": "Feed Storage",
                            "type": "container",
                            "children": [
                                {
                                    "id": "hay",
                                    "name": "Hay",
                                    "type": "item",
                                    "children": [],
                                }
                            ],
                        },
                    ],
                },
                {
                    "id": "storage",
                    "name": "Storage Building",
                    "type": "container",
                    "children": [
                        {
                            "id": "equipment",
                            "name": "Equipment",
                            "type": "item",
                            "children": [],
                        }
                    ],
                },
            ],
        }

    def test_excludes_command_center(self):
        buildings = get_inspection_buildings(self.farm)

        names = [building["name"] for building in buildings]

        self.assertEqual(
            names,
            ["Barn", "Storage Building"],
        )

    def test_inspects_nested_containers_and_items(self):
        buildings = get_inspection_buildings(self.farm)
        barn = buildings[0]

        report = inspect_building(barn)

        names = [item["name"] for item in report["contents"]]

        self.assertEqual(
            names,
            ["Animal Pen", "Cow", "Feed Storage", "Hay"],
        )

        self.assertEqual(report["contentCount"], 4)
        self.assertEqual(report["status"], "inspected")

    def test_preserves_nested_ancestor_hierarchy(self):
        barn = get_inspection_buildings(self.farm)[0]

        report = inspect_building(barn)

        cow = next(
            item for item in report["contents"]
            if item["name"] == "Cow"
        )

        self.assertEqual(
            cow["ancestors"],
            ["Barn", "Animal Pen"],
        )

    def test_inspects_storage_building_contents(self):
        storage = get_inspection_buildings(self.farm)[1]

        report = inspect_building(storage)

        self.assertEqual(report["buildingName"], "Storage Building")
        self.assertEqual(report["contentCount"], 1)
        self.assertEqual(report["contents"][0]["name"], "Equipment")


if __name__ == "__main__":
    unittest.main()