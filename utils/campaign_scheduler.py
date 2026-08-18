from apscheduler.schedulers.background import BackgroundScheduler

from utils.campaign_service import run_due_campaigns

scheduler = BackgroundScheduler()


def start_campaign_scheduler() -> None:
    if not scheduler.running:
        scheduler.add_job(run_due_campaigns, "interval", seconds=30, id="campaign_runner", replace_existing=True)
        scheduler.start()


def stop_campaign_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
