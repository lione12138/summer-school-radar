from __future__ import annotations

from .site_assets import render_template


def how_it_works_section() -> str:
    steps = [
        {
            "number": "1",
            "title": "Find official calls",
            "body": "We scan university, institute and society websites on Mondays, Wednesdays and Fridays. Targeted searches can surface additional official calls.",
            "title_key": "how.1.title",
            "body_key": "how.1.body",
        },
        {
            "number": "2",
            "title": "Extract evidence",
            "body": "We collect dates, location, eligibility and costs, keeping excerpts from the original announcement.",
            "title_key": "how.2.title",
            "body_key": "how.2.body",
        },
        {
            "number": "3",
            "title": "Check the conditions",
            "body": "We check the application window and on-site format, then distinguish support for admitted students from competitive awards and self-funded places.",
            "title_key": "how.3.title",
            "body_key": "how.3.body",
        },
        {
            "number": "4",
            "title": "Refresh deadlines",
            "body": "We check deadlines daily. Eligible past editions stay in the archive for comparison.",
            "title_key": "how.4.title",
            "body_key": "how.4.body",
        },
    ]
    return render_template("home/how.html", steps=steps)


def about_section() -> str:
    return render_template("home/about.html")


def faq_section() -> str:
    items = [
        {
            "question_key": "faq.1.q",
            "answer_key": "faq.1.a",
            "question": "Does it cost anything to use Summa?",
            "answer": "Browsing is free and requires no account. Each organizer sets its own fees and funding conditions.",
        },
        {
            "question_key": "faq.2.q",
            "answer_key": "faq.2.a",
            "question": "How often is it updated?",
            "answer": "Deadlines are refreshed daily. Full scans are scheduled for Monday, Wednesday and Friday. The date of the last source scan is shown separately.",
        },
        {
            "question_key": "faq.3.q",
            "answer_key": "faq.3.a",
            "question": "Why are some scanned events not shown?",
            "answer": "An announcement may be missing a verified deadline or other essential information. Future calls and closed editions are listed separately.",
        },
        {
            "question_key": "faq.4.q",
            "answer_key": "faq.4.a",
            "question": "How do you avoid spam and low-quality listings?",
            "answer": "We look for an official source, check its evidence and apply the same publication rules to search results and regular scans.",
        },
        {
            "question_key": "faq.5.q",
            "answer_key": "faq.5.a",
            "question": "Can I suggest a source?",
            "answer": "Yes. Open an issue on GitHub with the source and its events page, and it can be added to the registry.",
        },
    ]
    return render_template("home/faq.html", items=items)
