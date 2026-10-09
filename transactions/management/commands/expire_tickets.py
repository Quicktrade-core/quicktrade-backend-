# transactions/management/commands/expire_tickets.py
"""
Sweep every ticket whose event end time has passed and flip ACTIVE → EXPIRED.

Usage:
    python manage.py expire_tickets

Schedule on Render:
    Add a Cron Job: every 30 minutes, command:
        python manage.py expire_tickets
"""

from django.core.management.base import BaseCommand
from core.tickets import expire_all_due_tickets


class Command(BaseCommand):
    help = "Expire ACTIVE tickets whose event end time has passed."

    def handle(self, *args, **options):
        count = expire_all_due_tickets()
        self.stdout.write(self.style.SUCCESS(f"Expired {count} ticket(s)."))