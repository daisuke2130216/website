from django.contrib import admin

from .models import Agent, Category, Team, Ticket, TicketEvent


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Agent)
class AgentAdmin(admin.ModelAdmin):
    list_display = ("name", "team", "is_active")
    list_filter = ("team", "is_active")
    search_fields = ("name",)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


class TicketEventInline(admin.TabularInline):
    model = TicketEvent
    extra = 0
    fields = ("created_at", "kind", "actor", "message")


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("number", "title", "priority", "status", "team", "assignee", "created_at", "sla_due_at", "resolved_at")
    list_filter = ("status", "priority", "team", "category", "channel")
    search_fields = ("number", "title", "requester")
    date_hierarchy = "created_at"
    list_select_related = ("team", "assignee")
    readonly_fields = ("number", "sla_due_at")
    autocomplete_fields = ("assignee",)
    inlines = [TicketEventInline]
    fieldsets = (
        (None, {"fields": ("number", "title", "description", "requester")}),
        ("分類", {"fields": ("category", "team", "assignee", "priority", "status", "channel")}),
        ("日時・SLA", {"fields": ("created_at", "first_response_at", "resolved_at", "sla_due_at", "satisfaction")}),
    )
