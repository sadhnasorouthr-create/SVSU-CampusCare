# Loaded automatically by gunicorn. Starts the escalation scheduler in every worker, even before the first request.
def post_worker_init(worker):
    import app
    import workflow
    workflow.start_scheduler(app)
