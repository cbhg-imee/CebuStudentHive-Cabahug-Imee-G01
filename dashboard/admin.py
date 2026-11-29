from django.contrib import admin

from .models import Comment, Post, Vote

class StaffContentAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Post)
class PostAdmin(StaffContentAdmin):
    list_display = ("title", "category", "status", "author", "created_at")
    list_filter = ("status", "category")

    def has_delete_permission(self, request, obj=None):
        return False


# Staff with the relevant delete permission can remove comments or votes.
admin.site.register(Vote, StaffContentAdmin)
admin.site.register(Comment, StaffContentAdmin)
