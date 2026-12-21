"""Demo data for local runs and recordings: several organizations, users, studies and interviews.

Every interview goes through the real interview engine with the fake AI, so findings, exports,
memory and payouts are produced exactly as in production. Safe to run twice: it stops if the
demo organizations exist. Refuses to run unless DJANGO_DEBUG is on or --allow-production is given.
"""

import random
import secrets
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Membership, Organization, User
from apps.analysis.services import request_run
from apps.common import outbox
from apps.common.models import OutboxMessage
from apps.interviews import engine
from apps.interviews.models import CallAttempt, Interview
from apps.lifecycle.services import request_deletion
from apps.participants.services import import_participants
from apps.studies.models import Study
from apps.studies.services import publish

MARKER = "@demo.fieldvoice.test"
FIRST = [
    "Amara",
    "Bilal",
    "Chen",
    "Dana",
    "Elif",
    "Farah",
    "Goran",
    "Hana",
    "Ivo",
    "Jun",
    "Kofi",
    "Lena",
    "Mateo",
    "Nia",
    "Omar",
    "Priya",
    "Quinn",
    "Rosa",
    "Sven",
    "Tariq",
]
LAST = [
    "Adeyemi",
    "Berg",
    "Costa",
    "Dube",
    "Evans",
    "Fischer",
    "Garcia",
    "Haddad",
    "Ito",
    "Jensen",
    "Khan",
    "Lopez",
    "Moreau",
    "Novak",
    "Okafor",
    "Patel",
    "Rossi",
    "Silva",
]

STUDIES: list[dict[str, Any]] = [
    {
        "org": "Northwind Transit Research",
        "title": "Getting to work",
        "goal": "understand how people commute and what would make it easier",
        "audience": "adults who commute at least three days a week",
        "payout": 1500,
        "memory": True,
        "participants": 24,
        "questions": [
            {
                "kind": "open",
                "text": "How do you usually get to work, and how does it go?",
                "follow_ups": 1,
            },
            {"kind": "scale", "text": "How satisfied are you with your commute?"},
            {
                "kind": "choice",
                "text": "How often do you work from home?",
                "options": ["Never", "Sometimes", "Often"],
            },
        ],
        "stories": [
            "I take the bus but it is often late, so parking would be easier if it were cheaper",
            "Cycling mostly, the new bike lanes help but parking a bike at the office is hard",
            "I drive, parking is expensive and traffic in the morning is terrible",
            "The train is reliable, the walk from the station is long but pleasant",
            "Bus then train, the connection is tight and the bus is often late",
            "I drive because there is no bus near my house, parking costs a fortune",
        ],
    },
    {
        "org": "Northwind Transit Research",
        "title": "Night bus safety",
        "goal": "learn how safe late night passengers feel",
        "audience": "people who travel after 10pm",
        "draft": True,
        "questions": [{"kind": "open", "text": "Tell me about your last trip home late at night."}],
    },
    {
        "org": "Harbor Health Insights",
        "title": "Clinic waiting times",
        "goal": "find out how patients experience waiting at the clinic",
        "audience": "patients who visited in the last three months",
        "payout": 2000,
        "memory": False,
        "participants": 20,
        "questions": [
            {
                "kind": "open",
                "text": "Tell me about the wait at your last clinic visit.",
                "follow_ups": 1,
            },
            {"kind": "scale", "text": "How fair did the waiting time feel?"},
            {
                "kind": "choice",
                "text": "How did you book the visit?",
                "options": ["Phone", "Online", "Walk-in"],
            },
        ],
        "stories": [
            "The waiting room was crowded and nobody told us how long the delay would be",
            "Booking online was easy but the waiting still took over an hour",
            "Staff were kind, the waiting was long but they kept us informed",
            "I waited two hours, the waiting room had nowhere to sit",
            "Short wait this time, the online booking showed the delay in advance",
        ],
    },
    {
        "org": "Lumen Retail Lab",
        "title": "Grocery delivery habits",
        "goal": "understand why people choose delivery or the shop",
        "audience": "households that bought groceries online this year",
        "payout": 0,
        "memory": False,
        "participants": 14,
        "closed": True,
        "questions": [
            {
                "kind": "open",
                "text": "What makes you choose delivery over going to the shop?",
                "follow_ups": 0,
            },
            {
                "kind": "choice",
                "text": "How often do you order?",
                "options": ["Weekly", "Monthly", "Rarely"],
            },
        ],
        "stories": [
            "Delivery saves time with the kids, but fresh fruit is better in the shop",
            "I order heavy things for delivery and buy fresh food in the shop",
            "Delivery slots are hard to get on weekends so I usually go myself",
        ],
    },
]
USERS = [
    ("owner.northwind", "Northwind Transit Research", "owner"),
    ("analyst.northwind", "Northwind Transit Research", "member"),
    ("owner.harbor", "Harbor Health Insights", "owner"),
    ("researcher.harbor", "Harbor Health Insights", "member"),
    ("owner.lumen", "Lumen Retail Lab", "owner"),
    # One consultant works for two organizations: the switcher in the header shows both.
    ("consultant", "Northwind Transit Research", "member"),
    ("consultant", "Harbor Health Insights", "member"),
]
# How each participant behaves, weighted towards finishing.
PERSONAS = ["complete"] * 14 + [
    "declines",
    "stops",
    "opts_out",
    "in_progress",
    "invited",
    "invited",
]


class Command(BaseCommand):
    help = "Create demo organizations, users, studies and interviews."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--password-file", type=Path, help="write the demo password here")
        parser.add_argument("--allow-production", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG and not options["allow_production"]:
            raise CommandError("Demo data is for local use. Pass --allow-production to insist.")
        if User.objects.filter(email__endswith=MARKER).exists():
            self.stdout.write("Demo data already exists; nothing to do.")
            return
        self.random = random.Random(7)  # noqa: S311  repeatable demo data, not secrets
        password = secrets.token_urlsafe(12)
        organizations = {
            name: Organization.objects.create(name=name) for name in {s["org"] for s in STUDIES}
        }
        users: dict[str, User] = {}
        for handle, org_name, role in USERS:
            if handle not in users:
                users[handle] = User.objects.create_user(f"{handle}{MARKER}", password)
            Membership.objects.create(
                organization=organizations[org_name], user=users[handle], role=role
            )
        for spec in STUDIES:
            self.make_study(spec, organizations[spec["org"]], users)
        self.drain()
        scope = organizations.values()
        studies = Study.objects.filter(organization__in=scope).count()
        interviews = Interview.objects.filter(organization__in=scope).count()
        if options["password_file"]:
            options["password_file"].write_text(password + "\n")
            options["password_file"].chmod(0o600)
            where = f"in {options['password_file']}"
        else:
            self.stdout.write(f"Password for every demo user: {password}")
            where = "above"
        self.stdout.write(
            self.style.SUCCESS(
                f"Created {len(organizations)} organizations, {len(users)} users "
                f"({', '.join(sorted(u.email for u in users.values()))}), "
                f"{studies} studies and {interviews} interviews. The password is {where}."
            )
        )

    def make_study(
        self, spec: dict[str, Any], organization: Organization, users: dict[str, User]
    ) -> None:
        owner = next(users[h] for h, o, r in USERS if o == spec["org"] and r == "owner")
        study = Study.objects.create(
            organization=organization,
            title=spec["title"],
            goal=spec["goal"],
            audience=spec["audience"],
            draft_questions=spec["questions"],
            memory_enabled=spec.get("memory", False),
            payout_amount_minor=spec.get("payout", 0),
            created_by=owner,
        )
        if spec.get("draft"):
            return
        publish(study, owner)
        study.refresh_from_db()
        rows = []
        for n in range(spec["participants"]):
            first, last = self.random.choice(FIRST), self.random.choice(LAST)
            ref = f"crm-{n + 100:04d}"
            # Messy references, as typed by hand in a CRM. Release B normalises them.
            messy = self.random.choice([ref, ref.upper(), f" {ref} ", ref.replace("-", " ")])
            row = {
                "name": f"{first} {last}",
                "email": f"{first}.{last}.{n}@example.com".lower(),
                "external_ref": messy,
            }
            if n % 3 == 0:
                # 555-0100 to 555-0199: reserved for fiction, and accepted as valid numbers.
                row["phone"] = f"+1202555{n % 100 + 100:04d}"
            rows.append(row)
        with transaction.atomic():
            result = import_participants(organization, rows, "GB")
            if result.skipped:
                raise CommandError(f"Demo rows were not imported: {result.skipped}")
            interviews = [
                Interview.objects.create(organization=organization, study=study, participant=p)
                for p in result.created
            ]
        stories = iter(self.random.sample(spec["stories"] * 6, len(spec["stories"]) * 6))
        for interview in interviews:
            persona = self.random.choice(PERSONAS)
            self.converse(interview, persona, stories)
        self.drain()
        if spec.get("payout"):
            request_run(study)
        if spec.get("closed"):
            study.status = Study.Status.CLOSED
            study.save(update_fields=["status", "updated_at"])
        # One participant asked to be deleted, so the data screen shows a verified deletion.
        finished = [i for i in interviews if i.status == Interview.Status.COMPLETED]
        if spec.get("memory") and finished:
            self.drain()
            request_deletion(finished[-1].participant, "request", owner)

    def converse(self, interview: Interview, persona: str, stories: Any) -> None:
        if persona == "invited":
            return
        attempt, turns = engine.start(interview, CallAttempt.Channel.TEXT)
        seen, last = turns[-1].sequence, turns[-1].text
        for step in range(20):
            text = self.answer(persona, step, last, stories)
            if text is None:
                break
            reply = engine.reply(attempt, seen, text)
            if not reply.turns:
                break
            seen, last = reply.turns[-1].sequence, reply.turns[-1].text
            if reply.ended:
                break
        interview.refresh_from_db()

    def answer(self, persona: str, step: int, question: str, stories: Any) -> str | None:
        lower = question.lower()
        if "agree to take part" in lower:
            return "No, thank you." if persona == "declines" else "Yes, that's fine."
        if persona == "stops" and step >= 2:
            return "Sorry, I need to stop now."
        if persona == "opts_out" and step >= 2:
            return "Please don't contact me again."
        if persona == "in_progress" and step >= 2:
            return None
        if "number from" in lower:
            return str(self.random.choice([2, 3, 4, 4, 5]))
        if "the options are:" in lower:
            options = question.split("The options are: ")[1].rstrip(".").split(", ")
            return self.random.choice(options)
        if "anything else" in lower:
            return "No, that's everything."
        return next(stories, "It is fine overall, nothing more to add.")

    def drain(self) -> None:
        """Run the jobs now, so the demo is complete when the command ends."""
        for _ in range(50):
            pending = OutboxMessage.objects.filter(
                status=OutboxMessage.Status.PENDING, available_at__lte=timezone.now()
            ).values_list("id", flat=True)
            batch = list(pending[:500])
            if not batch:
                return
            for message_id in batch:
                try:
                    outbox.run(str(message_id))
                except Exception as error:
                    self.stderr.write(
                        f"A job failed and will be retried by the worker: {type(error).__name__}"
                    )
