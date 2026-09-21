# marketplace/admin.py
from django.contrib import admin
from django.utils.html import format_html
from .models import Category, Listing, VideoListing, Comment


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'order', 'is_active', 'circle_preview', 'listing_count')
    list_editable = ('order', 'is_active')
    search_fields = ('name', 'slug')
    prepopulated_fields = {'slug': ('name',)}
    ordering = ('order', 'name')

    def circle_preview(self, obj):
        url = obj.image_url
        if not url:
            return "—"
        return format_html(
            '<img src="{}" style="width:40px;height:40px;border-radius:50%;object-fit:cover;" />',
            url,
        )
    circle_preview.short_description = 'Image'

    def listing_count(self, obj):
        return obj.listings.count()
    listing_count.short_description = 'Listings'


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'seller', 'category', 'price', 'available_now', 'created_at')
    list_filter = ('category', 'available_now', 'is_premium')
    search_fields = ('title', 'description', 'seller__email')
    raw_id_fields = ('seller',)


@admin.register(VideoListing)
class VideoListingAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'creator', 'views', 'created_at')
    search_fields = ('title', 'creator__email')
    raw_id_fields = ('creator',)


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'content', 'listing', 'video', 'created_at')
    search_fields = ('content', 'user__email')