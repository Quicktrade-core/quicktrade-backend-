# transactions/urls.py
from django.urls import path
from . import views

app_name = 'transactions'

urlpatterns = [
    # Cart
    path('cart/', views.cart_view, name='cart'),
    path('cart/count/', views.cart_count, name='cart_count'),
    path('cart/add/<str:listing_id>/', views.add_to_cart, name='add_to_cart'),
    path('cart/update/<int:item_id>/', views.update_cart_item, name='update_cart_item'),
    path('cart/remove/<int:item_id>/', views.remove_from_cart, name='remove_from_cart'),
    path('cart/clear/', views.clear_cart, name='clear_cart'),

    # Cart balance
    path('cart/allocate/', views.allocate_funds, name='allocate_funds'),
    path('cart/withdraw/', views.withdraw_funds, name='withdraw_funds'),

    # Tickets (buyer)
    path('tickets/', views.tickets_list, name='tickets_list'),
    path('tickets/count/', views.tickets_count, name='tickets_count'),
    path('tickets/<uuid:ticket_id>/', views.ticket_detail, name='ticket_detail'),
    path('tickets/<uuid:ticket_id>/transfer/', views.ticket_transfer, name='ticket_transfer'),

    # Tickets (scanner) — DORMANT
    path('tickets/<uuid:ticket_id>/redeem/', views.ticket_redeem, name='ticket_redeem'),
    path('tickets/verify/', views.ticket_verify_only, name='ticket_verify'),

    # Deals
    path('deal/create/<str:listing_id>/', views.create_deal, name='create_deal'),
    path('deal/<str:deal_id>/', views.deal_detail, name='deal_detail'),
    path('deal/<str:deal_id>/decline/', views.decline_deal, name='decline_deal'),
    path('deal/<str:deal_id>/report/', views.report_deal, name='report_deal'),

    # Escrow
    path('escrow/<str:deal_id>/', views.escrow_resolution, name='escrow_resolution'),
    path('escrow/<str:deal_id>/release/', views.release_funds, name='release_funds'),
    path('escrow/<str:deal_id>/dispute/', views.dispute_escrow, name='dispute_escrow'),
    path('escrow/<str:deal_id>/breakdown/', views.escrow_fee_breakdown, name='escrow_breakdown'),

    # Seller
    path('seller/deals/', views.seller_incoming_deals, name='seller_deals'),
    path('seller/deal/<str:deal_id>/', views.seller_deal_workflow, name='seller_deal_workflow'),
    path('seller/deal/<str:deal_id>/accept/', views.seller_accept_deal, name='seller_accept_deal'),

    # History
    path('history/', views.transaction_history, name='transaction_history'),
    path('history/<str:deal_id>/', views.transaction_detail, name='transaction_detail'),

    # Resolution
    path('resolution/<str:deal_id>/', views.resolution_chat_room, name='resolution_chat'),
    path('resolution/<str:deal_id>/message/', views.send_resolution_message, name='send_resolution_message'),
    path('judicial/<str:deal_id>/', views.judicial_report_engine, name='judicial_review'),

    # Payments
    path('payment/initiate/<str:deal_id>/', views.initiate_payment, name='initiate_payment'),
    path('payment/verify/', views.verify_payment, name='verify_payment'),
    path('payment/webhook/', views.paystack_webhook, name='paystack_webhook'),
]