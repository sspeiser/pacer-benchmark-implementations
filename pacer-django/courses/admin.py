from django.contrib import admin

from .models import (
    ActivityLog,
    Course,
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    CourseUser,
    LearningGoal,
    LearningGoalProgress,
    Material,
    Test,
    TestDate,
    TestRegistration,
    TestResult,
    Unit,
    UnitProgress,
)


class LearningGoalInline(admin.TabularInline):
    """Inline admin for learning goals within a unit."""

    model = LearningGoal
    extra = 1
    fields = ("description", "display_order")
    ordering = ("display_order",)


class MaterialInline(admin.TabularInline):
    """Inline admin for materials within a unit."""

    model = Material
    extra = 1
    fields = (
        "title",
        "link",
        "category",
        "material_type",
        "skill_level",
        "display_order",
    )
    ordering = ("display_order",)


class UnitInline(admin.TabularInline):
    """Inline admin for units within a course."""

    model = Unit
    extra = 0
    fields = ("running_number", "title")
    ordering = ("running_number",)


class TestInline(admin.TabularInline):
    """Inline admin for tests within a course."""

    model = Test
    extra = 0
    fields = ("running_number", "title", "after_unit")
    ordering = ("running_number",)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("title", "slug", "created_at")
    search_fields = ("title", "description")
    prepopulated_fields = {"slug": ("title",)}
    inlines = [UnitInline, TestInline]
    readonly_fields = ("created_at", "updated_at")


@admin.register(CourseUser)
class CourseUserAdmin(admin.ModelAdmin):
    """
    Admin for course-user relationships with role flags.

    Single admin for all course roles instead of separate admins.
    """

    list_display = (
        "user",
        "course",
        "is_participant",
        "is_instructor",
        "pace",
        "granted_at",
    )
    list_filter = ("is_participant", "is_instructor", "pace", "granted_at")
    search_fields = ("user__username", "course__title")
    autocomplete_fields = ["user", "course"]
    fieldsets = (
        (None, {"fields": ("user", "course")}),
        (
            "Roles",
            {
                "fields": ("is_participant", "is_instructor"),
                "description": "User can have multiple roles in the same course",
            },
        ),
        (
            "Participant Settings",
            {
                "fields": ("pace",),
                "description": "Only applies if is_participant is checked",
            },
        ),
        (
            "Metadata",
            {"fields": ("granted_at", "updated_at"), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("granted_at", "updated_at")


@admin.register(CourseAccessRequest)
class CourseAccessRequestAdmin(admin.ModelAdmin):
    list_display = ("user", "course", "requested_at")
    list_filter = ("requested_at",)
    search_fields = ("user__username", "course__title")
    autocomplete_fields = ["user", "course"]


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ("course", "running_number", "title")
    list_filter = ("course",)
    search_fields = ("title", "course__title", "running_number")
    inlines = [LearningGoalInline, MaterialInline]
    readonly_fields = ("created_at", "updated_at")


@admin.register(LearningGoal)
class LearningGoalAdmin(admin.ModelAdmin):
    list_display = ("unit", "description_preview", "display_order")
    list_filter = ("unit__course",)
    search_fields = ("description", "unit__title")
    ordering = ("unit", "display_order")

    def description_preview(self, obj):
        return (
            obj.description[:50] + "..."
            if len(obj.description) > 50
            else obj.description
        )

    description_preview.short_description = "Description"


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "unit",
        "category",
        "material_type",
        "skill_level",
        "display_order",
    )
    list_filter = ("category", "material_type", "skill_level", "unit__course")
    search_fields = ("title", "unit__title")
    ordering = ("unit", "display_order")


@admin.register(Test)
class TestAdmin(admin.ModelAdmin):
    list_display = ("course", "running_number", "title", "after_unit")
    list_filter = ("course",)
    search_fields = ("title", "description", "course__title")
    ordering = ("course", "running_number")


class TestDateInline(admin.TabularInline):
    """Inline admin for test dates within a course run."""

    model = TestDate
    extra = 0
    fields = ("scheduled_at", "registration_deadline")
    ordering = ("scheduled_at",)
    readonly_fields = ("scheduled_at",)
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


class CourseRunEnrollmentInline(admin.TabularInline):
    """Inline admin for enrollments in a course run."""

    model = CourseRunEnrollment
    extra = 0
    fields = ("user", "sequence", "enrolled_at")
    readonly_fields = ("enrolled_at",)
    autocomplete_fields = ["user"]


@admin.register(CourseRun)
class CourseRunAdmin(admin.ModelAdmin):
    list_display = (
        "course",
        "title",
        "semester",
        "study_program",
        "course_level",
        "instructor",
        "status",
        "start_date",
        "end_date",
        "weeks",
        "enrollment_open",
        "test_dates_count",
    )
    list_filter = ("course", "status", "enrollment_open", "start_date")
    search_fields = ("title", "course__title", "semester")
    date_hierarchy = "start_date"
    inlines = [TestDateInline, CourseRunEnrollmentInline]
    actions = ["generate_test_dates"]

    fieldsets = (
        (None, {"fields": ("course", "title", "enrollment_open")}),
        (
            "Identity",
            {
                "fields": (
                    "semester",
                    "study_program",
                    "course_level",
                    "instructor",
                    "status",
                ),
                "description": "Identity attributes and status of the course run",
            },
        ),
        (
            "Schedule",
            {
                "fields": ("start_date", "end_date", "weeks", "excluded_weeks"),
                "description": "excluded_weeks is a JSON list of week numbers to skip (e.g., [3, 7] for holidays)",
            },
        ),
        (
            "Test Configuration",
            {
                "fields": ("test_date_count",),
                "description": "Number of test dates to generate for this course run",
            },
        ),
    )

    def test_dates_count(self, obj):
        return obj.test_dates.count()

    test_dates_count.short_description = "Test Dates"


@admin.register(CourseRunEnrollment)
class CourseRunEnrollmentAdmin(admin.ModelAdmin):
    list_display = ("user", "course_run", "sequence", "enrolled_at")
    list_filter = ("course_run__course", "enrolled_at")
    search_fields = ("user__username", "course_run__title")
    autocomplete_fields = ["user", "course_run"]


@admin.register(TestDate)
class TestDateAdmin(admin.ModelAdmin):
    list_display = ("course_run", "scheduled_at", "registration_deadline")
    list_filter = ("course_run__course", "scheduled_at")
    search_fields = ("course_run__title", "course_run__course__title")
    date_hierarchy = "scheduled_at"


@admin.register(UnitProgress)
class UnitProgressAdmin(admin.ModelAdmin):
    list_display = ("user", "unit", "started_at", "finished_at", "is_finished")
    list_filter = ("unit__course", "started_at", "finished_at")
    search_fields = ("user__username", "unit__title")
    autocomplete_fields = ["user", "unit"]


@admin.register(LearningGoalProgress)
class LearningGoalProgressAdmin(admin.ModelAdmin):
    list_display = ("user", "learning_goal", "achieved_at")
    list_filter = ("learning_goal__unit__course", "achieved_at")
    search_fields = ("user__username", "learning_goal__description")
    autocomplete_fields = ["user", "learning_goal"]


@admin.register(TestRegistration)
class TestRegistrationAdmin(admin.ModelAdmin):
    list_display = ("user", "test", "test_date", "registered_at")
    list_filter = ("test__course", "registered_at")
    search_fields = ("user__username", "test__title")
    autocomplete_fields = ["user", "test", "test_date"]


@admin.register(TestResult)
class TestResultAdmin(admin.ModelAdmin):
    list_display = (
        "get_user",
        "get_test",
        "attended",
        "percentage",
        "passed",
        "recorded_at",
        "recorded_by",
    )
    list_filter = ("attended", "passed", "recorded_at")
    search_fields = (
        "test_registration__user__username",
        "test_registration__test__title",
    )
    autocomplete_fields = ["test_registration", "recorded_by"]
    readonly_fields = ("recorded_at",)

    def get_user(self, obj):
        return obj.test_registration.user.username

    get_user.short_description = "User"
    get_user.admin_order_field = "test_registration__user__username"

    def get_test(self, obj):
        return obj.test_registration.test.title

    get_test.short_description = "Test"
    get_test.admin_order_field = "test_registration__test__title"


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "course",
        "activity_type",
        "entity_type",
        "entity_id",
        "created_at",
    )
    list_filter = ("activity_type", "entity_type", "course", "created_at")
    search_fields = ("user__username", "course__title")
    readonly_fields = ("created_at",)
    date_hierarchy = "created_at"
