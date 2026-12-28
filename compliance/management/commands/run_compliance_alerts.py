from django.core.management.base import BaseCommand

from compliance.services import run_compliance_alerts


class Command(BaseCommand):
    help = 'Evaluate low-stock and bottle expiry thresholds and dispatch compliance notifications.'

    def add_arguments(self, parser):
        parser.add_argument('--email', action='store_true', help='Also send email notifications via Django mail backend.')
        parser.add_argument('--sds-years', type=int, default=5, help='Flag SDS older than N years.')

    def handle(self, *args, **options):
        res = run_compliance_alerts(
            send_email=options['email'],
            sds_max_age_years=options['sds_years'],
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Compliance check finished: {res['notifications_created']} notification(s) created; "
                f"{len(res['summary']['low_stock_items'])} low-stock items, "
                f"{len(res['summary']['expiring_containers'])} expiring containers."
            )
        )
