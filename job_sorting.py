SORT_OPTIONS = ["Newest first", "Oldest first", "Company (A-Z)", "Title (A-Z)"]


def sort_jobs(jobs, sort_by):
    if sort_by == "Newest first":
        return sorted(
            jobs,
            key=lambda job: job.get("cached_at", 0) or 0,
            reverse=True,
        )
    if sort_by == "Oldest first":
        return sorted(jobs, key=lambda job: job.get("cached_at", 0) or 0)
    if sort_by == "Company (A-Z)":
        return sorted(jobs, key=lambda job: str(job.get("company", "")).casefold())
    if sort_by == "Title (A-Z)":
        return sorted(jobs, key=lambda job: str(job.get("title", "")).casefold())
    raise ValueError(f"Unsupported sort option: {sort_by}")
