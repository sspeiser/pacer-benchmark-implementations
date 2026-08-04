"""
Django management command to import courses from TOML or YAML files.

Usage:
    python manage.py import_course path/to/course.toml
    python manage.py import_course path/to/course.yaml
    python manage.py import_course examples/java-programming.yaml
"""

import tomllib
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

import yaml

from courses.models import Course, LearningGoal, Material, Test, Unit


class Command(BaseCommand):
    help = "Import a course from a TOML or YAML file"

    def add_arguments(self, parser):
        parser.add_argument("file", type=str, help="Path to the TOML or YAML file")
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Overwrite existing course with same slug",
        )

    def handle(self, *args, **options):
        file_path = Path(options["file"])

        if not file_path.exists():
            raise CommandError(f"File not found: {file_path}")

        self.stdout.write(f"Reading {file_path}...")

        # Determine file type and parse accordingly
        suffix = file_path.suffix.lower()

        if suffix in [".yaml", ".yml"]:
            with open(file_path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
        elif suffix == ".toml":
            with open(file_path, "rb") as f:
                data = tomllib.load(f)
        else:
            raise CommandError(
                f"Unsupported file format: {suffix}. Please use .toml, .yaml, or .yml"
            )

        # Normalize data structure to handle both TOML and YAML formats
        data = self._normalize_data(data)

        # Import the course
        self.import_course(data, options["overwrite"])

    def _normalize_data(self, data):
        """
        Normalize data structure to handle both TOML and YAML formats.

        TOML uses camelCase (e.g., runningNumber, learningGoals)
        YAML uses snake_case (e.g., running_number, learning_goals)

        This method converts YAML format to the expected TOML-like format.
        """
        # Handle course-level data
        if "course" in data:
            # YAML format has nested 'course' key
            course_data = data["course"]
            normalized = {
                "name": course_data.get("title", ""),
                "description": course_data.get("description", ""),
            }
            if "slug" in course_data:
                normalized["slug"] = course_data["slug"]
        else:
            # TOML format is already flat
            normalized = data.copy()

        # Normalize units
        units = data.get("units", [])
        normalized_units = []

        for unit in units:
            normalized_unit = {
                "runningNumber": unit.get("running_number", unit.get("runningNumber")),
                "name": unit.get("title", unit.get("name")),
            }

            # Normalize learning goals
            learning_goals = unit.get("learning_goals", unit.get("learningGoals", []))
            normalized_goals = []
            for goal in learning_goals:
                normalized_goals.append(
                    {
                        "description": goal.get("description", ""),
                        "display_order": goal.get("display_order", 0),
                    }
                )
            normalized_unit["learningGoals"] = normalized_goals

            # Normalize materials
            # YAML format uses: category, material_type
            # TOML format uses: role, type
            materials = unit.get("materials", [])
            normalized_materials = []
            for mat in materials:
                normalized_materials.append(
                    {
                        "description": mat.get("title", mat.get("description", "")),
                        "link": mat.get("link", ""),
                        # YAML uses 'category', TOML uses 'role'
                        "category": mat.get(
                            "category", mat.get("role", "OPTIONAL")
                        ).upper(),
                        # YAML uses 'material_type', TOML uses 'type'
                        "material_type": mat.get(
                            "material_type", mat.get("type", "OTHER")
                        ).upper(),
                        # skill_level is the same in both formats
                        "skill_level": mat.get("skill_level", "BASIC").upper(),
                    }
                )
            normalized_unit["materials"] = normalized_materials

            normalized_units.append(normalized_unit)

        normalized["units"] = normalized_units

        # Normalize tests
        tests = data.get("tests", [])
        normalized_tests = []
        for test in tests:
            normalized_tests.append(
                {
                    "running_number": test.get("running_number"),
                    "title": test.get("title", ""),
                    "description": test.get("description", ""),
                    "after_unit": test.get("after_unit_number", test.get("after_unit")),
                }
            )
        normalized["tests"] = normalized_tests

        return normalized

    @transaction.atomic
    def import_course(self, data, overwrite=False):
        """Import course data within a database transaction."""

        # Generate slug from course name
        from django.utils.text import slugify

        slug = slugify(data["name"])

        # Check if course exists
        if Course.objects.filter(slug=slug).exists():
            if not overwrite:
                raise CommandError(
                    f'Course with slug "{slug}" already exists. '
                    f"Use --overwrite to replace it."
                )
            # Delete tests first (they have PROTECT on after_unit FK)
            existing_course = Course.objects.get(slug=slug)
            Test.objects.filter(course=existing_course).delete()
            # Now delete the course (CASCADE will delete units and other related objects)
            existing_course.delete()
            self.stdout.write(self.style.WARNING(f"Deleted existing course: {slug}"))

        # Create course
        course = Course.objects.create(
            title=data["name"], description=data.get("description", ""), slug=slug
        )
        self.stdout.write(self.style.SUCCESS(f"Created course: {course.title}"))

        # Import units
        units_data = data.get("units", [])
        unit_map = {}  # Map running_number to Unit object

        for unit_data in units_data:
            unit = Unit.objects.create(
                course=course,
                running_number=unit_data["runningNumber"],
                title=unit_data["name"],
            )
            unit_map[unit.running_number] = unit
            self.stdout.write(f"  Created unit {unit.running_number}: {unit.title}")

            # Import learning goals for this unit
            for idx, goal_data in enumerate(unit_data.get("learningGoals", [])):
                LearningGoal.objects.create(
                    unit=unit,
                    description=goal_data["description"],
                    display_order=idx,
                )

            # Import materials for this unit
            for idx, material_data in enumerate(unit_data.get("materials", [])):
                category = material_data.get("category", "OPTIONAL")
                material_type = material_data.get("material_type", "OTHER")

                Material.objects.create(
                    unit=unit,
                    title=material_data.get("description", "Untitled"),
                    link=material_data.get("link", ""),
                    category=category,
                    material_type=material_type,
                    skill_level=material_data.get("skill_level", "BASIC").upper(),
                    display_order=idx,
                )

        self.stdout.write(
            f"  Imported {len(units_data)} units with learning goals and materials"
        )

        # Import tests
        tests_data = data.get("tests", [])
        for test_data in tests_data:
            after_unit_number = test_data["after_unit"]
            after_unit = unit_map.get(after_unit_number)

            if not after_unit:
                self.stdout.write(
                    self.style.WARNING(
                        f"  Warning: Unit {after_unit_number} not found for test {test_data['title']}"
                    )
                )
                continue

            Test.objects.create(
                course=course,
                running_number=test_data["running_number"],
                title=test_data["title"],
                description=test_data.get("description", ""),
                after_unit=after_unit,
            )
            self.stdout.write(
                f"  Created test {test_data['running_number']}: {test_data['title']}"
            )

        self.stdout.write(
            self.style.SUCCESS(f"\n✓ Successfully imported course: {course.title}")
        )
        self.stdout.write(f"  Course slug: {course.slug}")
        self.stdout.write(f"  Units: {units_data and len(units_data)}")
        self.stdout.write(f"  Tests: {tests_data and len(tests_data)}")
        self.stdout.write(
            f"\nView in admin: http://127.0.0.1:8000/admin/courses/course/{course.id}/change/"
        )
