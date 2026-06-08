"""Seed script for comprehensive development data."""

from sqlalchemy.orm import Session
from app.core.database import SessionLocal, engine, Base
from app.core.security import get_password_hash
from app.models import (
    User, Repository, Issue, Label, Milestone, Comment,
    Group, Release, Project, ProjectColumn, ProjectCard,
    Folder, Document, DocumentRevision
)
from app.models.workspace import Workspace
from app.models.repository import RepositoryVisibility
from app.models.issue import IssueState, IssuePriority, issue_label_table, issue_assignee_table, issue_group_table
from app.models.group import GroupState
from app.models.release import ReleaseState
from app.models.project import ProjectState
from datetime import datetime, timedelta
import uuid


def create_seed_data():
    """Create comprehensive seed data for development."""
    db = SessionLocal()

    try:
        # Check if users already exist
        if db.query(User).first():
            print("Seed data already exists. Skipping...")
            return

        print("Creating seed data...")

        # ── Users ──────────────────────────────────────────
        user_alice = User(
            username="alice",
            email="alice@example.com",
            password_hash=get_password_hash("password123")
        )
        user_bob = User(
            username="bob",
            email="bob@example.com",
            password_hash=get_password_hash("password123")
        )
        user_charlie = User(
            username="charlie",
            email="charlie@example.com",
            password_hash=get_password_hash("password123")
        )

        db.add_all([user_alice, user_bob, user_charlie])
        db.flush()
        print("  ✓ Users created")

        # ── Repository ─────────────────────────────────────
        repo = Repository(
            owner_id=user_alice.id,
            name="demo-project",
            description="A full-featured demo project for testing GitHub Projects clone",
            visibility=RepositoryVisibility.PUBLIC
        )
        db.add(repo)
        db.flush()
        print("  ✓ Repository created")

        # ── Labels ─────────────────────────────────────────
        labels_data = [
            ("bug", "Something isn't working", "#EF4444"),
            ("feature", "New feature or request", "#10B981"),
            ("enhancement", "Improvement to existing feature", "#84CC16"),
            ("documentation", "Documentation improvements", "#8B5CF6"),
            ("ui", "User interface changes", "#3B82F6"),
            ("performance", "Performance improvements", "#F59E0B"),
            ("security", "Security-related changes", "#DC2626"),
            ("testing", "Testing improvements", "#06B6D4"),
            ("devops", "CI/CD and deployment", "#64748B"),
            ("priority:high", "High priority", "#DC2626"),
            ("priority:low", "Low priority", "#94A3B8"),
            ("good first issue", "Good for newcomers", "#A855F7"),
        ]

        labels = {}
        for name, desc, color in labels_data:
            label = Label(repository_id=repo.id, name=name, description=desc, color=color)
            db.add(label)
            labels[name] = label

        db.flush()
        print("  ✓ Labels created")

        # ── Milestones ─────────────────────────────────────
        milestone_v1 = Milestone(
            repository_id=repo.id,
            title="v1.0.0 - MVP",
            description="Minimum viable product with core features",
            state=IssueState.OPEN,
            due_date=datetime.utcnow() + timedelta(days=30)
        )
        milestone_v2 = Milestone(
            repository_id=repo.id,
            title="v2.0.0 - Extended",
            description="Extended feature set with collaboration",
            state=IssueState.OPEN,
            due_date=datetime.utcnow() + timedelta(days=90)
        )

        db.add_all([milestone_v1, milestone_v2])
        db.flush()
        print("  ✓ Milestones created")

        # ── Groups (nested hierarchy) ──────────────────────
        group_auth_epic = Group(
            repository_id=repo.id,
            name="Authentication Epic",
            description="All authentication and authorization features",
            kind="epic",
            color="#6366F1",
            state=GroupState.OPEN,
            position=0,
            path=str(uuid.uuid4()).replace('-', '_')
        )
        db.add(group_auth_epic)
        db.flush()
        group_auth_epic.path = str(group_auth_epic.id).replace('-', '_')

        group_oauth = Group(
            repository_id=repo.id,
            parent_id=group_auth_epic.id,
            name="OAuth Integration",
            description="OAuth2 provider integration (Google, GitHub)",
            kind="feature",
            color="#3B82F6",
            state=GroupState.OPEN,
            position=0,
            path=f"{group_auth_epic.path}.{str(uuid.uuid4()).replace('-', '_')}"
        )
        db.add(group_oauth)
        db.flush()
        group_oauth.path = f"{group_auth_epic.path}.{str(group_oauth.id).replace('-', '_')}"

        group_2fa = Group(
            repository_id=repo.id,
            parent_id=group_auth_epic.id,
            name="Two-Factor Auth",
            description="Two-factor authentication support",
            kind="feature",
            color="#10B981",
            state=GroupState.OPEN,
            position=1,
            path=f"{group_auth_epic.path}.{str(uuid.uuid4()).replace('-', '_')}"
        )
        db.add(group_2fa)
        db.flush()
        group_2fa.path = f"{group_auth_epic.path}.{str(group_2fa.id).replace('-', '_')}"

        group_ui_epic = Group(
            repository_id=repo.id,
            name="UI/UX Epic",
            description="User interface and experience improvements",
            kind="epic",
            color="#EC4899",
            state=GroupState.OPEN,
            position=1,
            path=str(uuid.uuid4()).replace('-', '_')
        )
        db.add(group_ui_epic)
        db.flush()
        group_ui_epic.path = str(group_ui_epic.id).replace('-', '_')

        group_dark_mode = Group(
            repository_id=repo.id,
            parent_id=group_ui_epic.id,
            name="Dark Mode",
            description="System-wide dark mode support",
            kind="feature",
            color="#1E293B",
            state=GroupState.OPEN,
            position=0,
            path=f"{group_ui_epic.path}.{str(uuid.uuid4()).replace('-', '_')}"
        )
        db.add(group_dark_mode)
        db.flush()
        group_dark_mode.path = f"{group_ui_epic.path}.{str(group_dark_mode.id).replace('-', '_')}"

        group_responsive = Group(
            repository_id=repo.id,
            parent_id=group_ui_epic.id,
            name="Responsive Design",
            description="Mobile and tablet responsive layouts",
            kind="feature",
            color="#F97316",
            state=GroupState.OPEN,
            position=1,
            path=f"{group_ui_epic.path}.{str(uuid.uuid4()).replace('-', '_')}"
        )
        db.add(group_responsive)
        db.flush()
        group_responsive.path = f"{group_ui_epic.path}.{str(group_responsive.id).replace('-', '_')}"

        group_perf = Group(
            repository_id=repo.id,
            name="Performance Theme",
            description="Cross-cutting performance improvements",
            kind="theme",
            color="#F59E0B",
            state=GroupState.OPEN,
            position=2,
            path=str(uuid.uuid4()).replace('-', '_')
        )
        db.add(group_perf)
        db.flush()
        group_perf.path = str(group_perf.id).replace('-', '_')

        db.flush()
        print("  ✓ Groups created (3 top-level, 4 children)")

        # ── Releases ───────────────────────────────────────
        release_v1 = Release(
            repository_id=repo.id,
            name="v1.0.0",
            description="Initial release with core features: authentication, issues, and basic project management",
            state=ReleaseState.IN_PROGRESS,
            target_date=datetime.utcnow() + timedelta(days=14)
        )
        release_v11 = Release(
            repository_id=repo.id,
            name="v1.1.0",
            description="Bug fixes and minor improvements",
            state=ReleaseState.PLANNED,
            target_date=datetime.utcnow() + timedelta(days=45)
        )
        release_v09 = Release(
            repository_id=repo.id,
            name="v0.9.0-beta",
            description="Beta release for early testers",
            state=ReleaseState.RELEASED,
            target_date=datetime.utcnow() - timedelta(days=7),
            released_at=datetime.utcnow() - timedelta(days=5)
        )
        release_cancelled = Release(
            repository_id=repo.id,
            name="v0.8.0-alpha",
            description="Cancelled alpha release",
            state=ReleaseState.CANCELLED,
            target_date=datetime.utcnow() - timedelta(days=30)
        )

        db.add_all([release_v1, release_v11, release_v09, release_cancelled])
        db.flush()
        print("  ✓ Releases created (4 in different states)")

        # ── Issues ─────────────────────────────────────────
        issues_data = [
            {
                "number": 1,
                "title": "Implement user registration flow",
                "body": "Create a complete user registration form with validation, email verification, and password strength requirements.\n\n## Requirements\n- Username validation (3-20 chars, alphanumeric)\n- Email verification\n- Password strength meter\n- Terms of service checkbox",
                "state": IssueState.CLOSED,
                "priority": IssuePriority.HIGH,
                "author": user_alice,
                "milestone": milestone_v1,
                "release": release_v09,
                "labels": ["feature", "security"],
                "assignees": [user_alice],
                "groups": [group_auth_epic],
                "closed_at": datetime.utcnow() - timedelta(days=10)
            },
            {
                "number": 2,
                "title": "Fix login page not redirecting after authentication",
                "body": "After successful login, users are stuck on the login page instead of being redirected to the dashboard.\n\n## Steps to Reproduce\n1. Navigate to /login\n2. Enter valid credentials\n3. Click Sign In\n4. Page stays on /login instead of redirecting",
                "state": IssueState.CLOSED,
                "priority": IssuePriority.CRITICAL,
                "author": user_bob,
                "milestone": milestone_v1,
                "release": release_v09,
                "labels": ["bug", "priority:high"],
                "assignees": [user_bob],
                "groups": [group_auth_epic],
                "closed_at": datetime.utcnow() - timedelta(days=8)
            },
            {
                "number": 3,
                "title": "Add OAuth2 Google Sign-In",
                "body": "Integrate Google OAuth2 for social login. Users should be able to sign in with their Google account.\n\n## Acceptance Criteria\n- Google Sign-In button on login page\n- Account linking for existing users\n- Profile picture imported from Google",
                "state": IssueState.OPEN,
                "priority": IssuePriority.HIGH,
                "author": user_alice,
                "milestone": milestone_v1,
                "release": release_v1,
                "labels": ["feature", "enhancement"],
                "assignees": [user_charlie],
                "groups": [group_auth_epic, group_oauth],
            },
            {
                "number": 4,
                "title": "Implement dark mode across all components",
                "body": "Add system-wide dark mode support using Tailwind's dark mode variant. Should respect system preferences and allow manual toggle.",
                "state": IssueState.OPEN,
                "priority": IssuePriority.NORMAL,
                "author": user_bob,
                "milestone": milestone_v1,
                "release": release_v1,
                "labels": ["enhancement", "ui"],
                "assignees": [user_bob],
                "groups": [group_ui_epic, group_dark_mode],
            },
            {
                "number": 5,
                "title": "Improve page load performance on mobile",
                "body": "Mobile page load times are exceeding 3 seconds. Need to investigate and optimize bundle size, image loading, and API calls.\n\nCurrent metrics:\n- FCP: 2.8s\n- LCP: 4.1s\n- TTI: 5.2s\n\nTarget:\n- FCP: <1.5s\n- LCP: <2.5s\n- TTI: <3s",
                "state": IssueState.OPEN,
                "priority": IssuePriority.HIGH,
                "author": user_charlie,
                "milestone": milestone_v1,
                "release": release_v1,
                "labels": ["performance", "priority:high"],
                "assignees": [user_alice, user_charlie],
                "groups": [group_perf, group_responsive],
            },
            {
                "number": 6,
                "title": "Add comprehensive API documentation",
                "body": "Document all API endpoints using OpenAPI/Swagger. Include request/response examples, error codes, and authentication requirements.",
                "state": IssueState.OPEN,
                "priority": IssuePriority.NORMAL,
                "author": user_alice,
                "milestone": milestone_v2,
                "release": release_v11,
                "labels": ["documentation"],
                "assignees": [user_alice],
                "groups": [],
            },
            {
                "number": 7,
                "title": "Implement two-factor authentication",
                "body": "Add TOTP-based two-factor authentication support.\n\n## Requirements\n- QR code generation for authenticator apps\n- Backup codes\n- Remember device option (30 days)\n- Admin can enforce 2FA for all users",
                "state": IssueState.OPEN,
                "priority": IssuePriority.NORMAL,
                "author": user_alice,
                "milestone": milestone_v2,
                "release": release_v11,
                "labels": ["feature", "security"],
                "assignees": [],
                "groups": [group_auth_epic, group_2fa],
            },
            {
                "number": 8,
                "title": "Add keyboard shortcuts for common actions",
                "body": "Implement keyboard shortcuts throughout the app:\n- `g i` - Go to issues\n- `g p` - Go to projects\n- `g g` - Go to groups\n- `c` - Create new issue\n- `?` - Show shortcut help\n- `/` - Focus search",
                "state": IssueState.OPEN,
                "priority": IssuePriority.LOW,
                "author": user_bob,
                "milestone": milestone_v2,
                "release": None,
                "labels": ["enhancement", "ui", "good first issue"],
                "assignees": [],
                "groups": [group_ui_epic],
            },
            {
                "number": 9,
                "title": "Fix memory leak in file upload component",
                "body": "The file upload component isn't cleaning up object URLs, causing memory leaks when uploading multiple files in a session.",
                "state": IssueState.OPEN,
                "priority": IssuePriority.HIGH,
                "author": user_charlie,
                "milestone": milestone_v1,
                "release": release_v1,
                "labels": ["bug", "performance", "priority:high"],
                "assignees": [user_charlie],
                "groups": [group_perf],
            },
            {
                "number": 10,
                "title": "Set up CI/CD pipeline with GitHub Actions",
                "body": "Create GitHub Actions workflow for:\n- Lint checking\n- Unit tests\n- Integration tests\n- Build verification\n- Automatic deployment to staging on PR merge",
                "state": IssueState.OPEN,
                "priority": IssuePriority.NORMAL,
                "author": user_alice,
                "milestone": milestone_v1,
                "release": release_v1,
                "labels": ["devops", "testing"],
                "assignees": [user_alice],
                "groups": [],
            },
        ]

        created_issues = []
        for issue_data in issues_data:
            issue = Issue(
                repository_id=repo.id,
                number=issue_data["number"],
                title=issue_data["title"],
                body=issue_data["body"],
                state=issue_data["state"],
                priority=issue_data["priority"],
                author_id=issue_data["author"].id,
                milestone_id=issue_data["milestone"].id if issue_data.get("milestone") else None,
                release_id=issue_data["release"].id if issue_data.get("release") else None,
                closed_at=issue_data.get("closed_at"),
            )
            db.add(issue)
            db.flush()

            # Add labels
            for label_name in issue_data.get("labels", []):
                if label_name in labels:
                    db.execute(
                        issue_label_table.insert().values(
                            issue_id=issue.id,
                            label_id=labels[label_name].id
                        )
                    )

            # Add assignees
            for assignee in issue_data.get("assignees", []):
                db.execute(
                    issue_assignee_table.insert().values(
                        issue_id=issue.id,
                        assignee_id=assignee.id
                    )
                )

            # Add groups
            for group in issue_data.get("groups", []):
                db.execute(
                    issue_group_table.insert().values(
                        issue_id=issue.id,
                        group_id=group.id
                    )
                )

            created_issues.append(issue)

        db.flush()
        print("  ✓ Issues created (10 with labels, assignees, groups)")

        # ── Comments ───────────────────────────────────────
        comments_data = [
            (created_issues[0], user_bob, "I can help with the email verification part. I've done this before with SendGrid."),
            (created_issues[0], user_alice, "Great! Let's use SendGrid then. I'll set up the API keys."),
            (created_issues[0], user_alice, "Email verification is now working. Closing this issue."),
            (created_issues[1], user_alice, "I think this is related to the middleware not forwarding the redirect response properly."),
            (created_issues[1], user_bob, "Fixed! The issue was in the middleware - it was intercepting the redirect. PR #15 is ready for review."),
            (created_issues[2], user_charlie, "I've started looking into the Google OAuth2 integration. The main challenge is handling account linking."),
            (created_issues[3], user_bob, "I'll create a branch for this. Thinking of using CSS variables for theming."),
            (created_issues[4], user_alice, "Let's start by auditing the bundle size with webpack-bundle-analyzer."),
            (created_issues[4], user_charlie, "Good idea. I've run the analysis and the main culprit is the markdown library - it's importing the full parser."),
            (created_issues[8], user_alice, "Can you add a repro case? I want to make sure we fix the root cause."),
        ]

        for issue, author, body in comments_data:
            comment = Comment(
                issue_id=issue.id,
                author_id=author.id,
                body=body
            )
            db.add(comment)

        db.flush()
        print("  ✓ Comments created")

        # ── Project (Kanban Board) ─────────────────────────
        project = Project(
            repository_id=repo.id,
            name="Q1 2024 Sprint Board",
            description="Sprint planning and tracking for Q1 2024",
            state=ProjectState.OPEN
        )
        db.add(project)
        db.flush()

        # Create columns
        col_todo = ProjectColumn(project_id=project.id, name="To Do", position=0)
        col_in_progress = ProjectColumn(project_id=project.id, name="In Progress", position=1)
        col_review = ProjectColumn(project_id=project.id, name="In Review", position=2)
        col_done = ProjectColumn(project_id=project.id, name="Done", position=3)

        db.add_all([col_todo, col_in_progress, col_review, col_done])
        db.flush()

        # Create cards
        cards_data = [
            (col_todo, created_issues[5], None, 0),    # API docs
            (col_todo, created_issues[6], None, 1),    # 2FA
            (col_todo, created_issues[7], None, 2),    # Keyboard shortcuts
            (col_todo, None, "Research new authentication methods", 3),
            (col_in_progress, created_issues[2], None, 0),  # OAuth
            (col_in_progress, created_issues[3], None, 1),  # Dark mode
            (col_in_progress, created_issues[8], None, 2),  # Memory leak
            (col_in_progress, None, "Set up staging environment", 3),
            (col_review, created_issues[4], None, 0),  # Performance
            (col_review, created_issues[9], None, 1),  # CI/CD
            (col_done, created_issues[0], None, 0),    # Registration
            (col_done, created_issues[1], None, 1),    # Login redirect fix
        ]

        for column, issue, note, position in cards_data:
            card = ProjectCard(
                column_id=column.id,
                issue_id=issue.id if issue else None,
                note=note,
                position=position
            )
            db.add(card)

        db.flush()
        print("  ✓ Project board created (4 columns, 12 cards)")

        # ── Folders ────────────────────────────────────────
        folder_root_docs = Folder(
            repository_id=repo.id,
            name="docs",
            path=str(uuid.uuid4()).replace('-', '_')
        )
        db.add(folder_root_docs)
        db.flush()
        folder_root_docs.path = str(folder_root_docs.id).replace('-', '_')

        folder_api = Folder(
            repository_id=repo.id,
            parent_id=folder_root_docs.id,
            name="api",
            path=f"{folder_root_docs.path}.{str(uuid.uuid4()).replace('-', '_')}"
        )
        db.add(folder_api)
        db.flush()
        folder_api.path = f"{folder_root_docs.path}.{str(folder_api.id).replace('-', '_')}"

        folder_guides = Folder(
            repository_id=repo.id,
            parent_id=folder_root_docs.id,
            name="guides",
            path=f"{folder_root_docs.path}.{str(uuid.uuid4()).replace('-', '_')}"
        )
        db.add(folder_guides)
        db.flush()
        folder_guides.path = f"{folder_root_docs.path}.{str(folder_guides.id).replace('-', '_')}"

        db.flush()
        print("  ✓ Folders created (3: docs, api, guides)")

        # ── Documents with revisions ───────────────────────
        # Document 1: Getting Started Guide
        doc1 = Document(
            repository_id=repo.id,
            folder_id=folder_guides.id,
            title="Getting Started",
            author_id=user_alice.id
        )
        db.add(doc1)
        db.flush()

        doc1_rev1 = DocumentRevision(
            document_id=doc1.id,
            revision_number=1,
            editor_id=user_alice.id,
            title="Getting Started",
            content_json={"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "Getting Started"}]}, {"type": "paragraph", "content": [{"type": "text", "text": "Welcome to the demo project! This guide will help you get started."}]}]},
            content_html="<h1>Getting Started</h1><p>Welcome to the demo project! This guide will help you get started.</p>",
            content_text="Getting Started\nWelcome to the demo project! This guide will help you get started.",
            summary="Initial draft"
        )
        doc1_rev2 = DocumentRevision(
            document_id=doc1.id,
            revision_number=2,
            editor_id=user_bob.id,
            title="Getting Started",
            content_json={"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "Getting Started"}]}, {"type": "paragraph", "content": [{"type": "text", "text": "Welcome to the demo project! Follow the steps below to get set up."}]}, {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Prerequisites"}]}, {"type": "bulletList", "content": [{"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Node.js 18+"}]}]}, {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "PostgreSQL 16+"}]}]}, {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Python 3.11+"}]}]}]}]},
            content_html="<h1>Getting Started</h1><p>Welcome to the demo project! Follow the steps below to get set up.</p><h2>Prerequisites</h2><ul><li>Node.js 18+</li><li>PostgreSQL 16+</li><li>Python 3.11+</li></ul>",
            content_text="Getting Started\nWelcome to the demo project! Follow the steps below to get set up.\nPrerequisites\n- Node.js 18+\n- PostgreSQL 16+\n- Python 3.11+",
            summary="Added prerequisites section"
        )
        doc1_rev3 = DocumentRevision(
            document_id=doc1.id,
            revision_number=3,
            editor_id=user_alice.id,
            title="Getting Started Guide",
            content_json={"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "Getting Started Guide"}]}, {"type": "paragraph", "content": [{"type": "text", "text": "Welcome to the demo project! Follow the steps below to get set up quickly."}]}, {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Prerequisites"}]}, {"type": "bulletList", "content": [{"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Node.js 18+"}]}]}, {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "PostgreSQL 16+"}]}]}, {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Python 3.11+"}]}]}, {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Docker (optional)"}]}]}]}, {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Installation"}]}, {"type": "codeBlock", "content": [{"type": "text", "text": "git clone https://github.com/example/demo-project.git\ncd demo-project\npnpm install\npnpm dev"}]}]},
            content_html="<h1>Getting Started Guide</h1><p>Welcome to the demo project!</p><h2>Prerequisites</h2><ul><li>Node.js 18+</li><li>PostgreSQL 16+</li><li>Python 3.11+</li><li>Docker (optional)</li></ul><h2>Installation</h2><pre><code>git clone ...\ncd demo-project\npnpm install\npnpm dev</code></pre>",
            content_text="Getting Started Guide\nWelcome to the demo project!\nPrerequisites\n- Node.js 18+\n- PostgreSQL 16+\n- Python 3.11+\n- Docker (optional)\nInstallation\ngit clone ...\ncd demo-project\npnpm install\npnpm dev",
            summary="Updated title, added Docker and installation section"
        )
        db.add_all([doc1_rev1, doc1_rev2, doc1_rev3])
        db.flush()
        doc1.current_revision_id = doc1_rev3.id

        # Document 2: API Reference
        doc2 = Document(
            repository_id=repo.id,
            folder_id=folder_api.id,
            title="API Reference",
            author_id=user_alice.id
        )
        db.add(doc2)
        db.flush()

        doc2_rev1 = DocumentRevision(
            document_id=doc2.id,
            revision_number=1,
            editor_id=user_alice.id,
            title="API Reference",
            content_json={"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "API Reference"}]}, {"type": "paragraph", "content": [{"type": "text", "text": "Complete API documentation for the GitHub Projects Clone."}]}, {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Authentication"}]}, {"type": "paragraph", "content": [{"type": "text", "text": "All API endpoints require a Bearer token."}]}]},
            content_html="<h1>API Reference</h1><p>Complete API documentation.</p><h2>Authentication</h2><p>All API endpoints require a Bearer token.</p>",
            content_text="API Reference\nComplete API documentation.\nAuthentication\nAll API endpoints require a Bearer token.",
            summary="Initial API docs"
        )
        db.add(doc2_rev1)
        db.flush()
        doc2.current_revision_id = doc2_rev1.id

        # Document 3: Architecture Overview
        doc3 = Document(
            repository_id=repo.id,
            folder_id=folder_root_docs.id,
            title="Architecture Overview",
            author_id=user_charlie.id
        )
        db.add(doc3)
        db.flush()

        doc3_rev1 = DocumentRevision(
            document_id=doc3.id,
            revision_number=1,
            editor_id=user_charlie.id,
            title="Architecture Overview",
            content_json={"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "Architecture Overview"}]}, {"type": "paragraph", "content": [{"type": "text", "text": "This document describes the high-level architecture of the system."}]}, {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Tech Stack"}]}, {"type": "bulletList", "content": [{"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Frontend: Next.js 15 (App Router)"}]}]}, {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Backend: FastAPI + SQLAlchemy"}]}]}, {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Database: PostgreSQL 16 with ltree"}]}]}]}]},
            content_html="<h1>Architecture Overview</h1><p>High-level architecture.</p><h2>Tech Stack</h2><ul><li>Frontend: Next.js 15</li><li>Backend: FastAPI</li><li>Database: PostgreSQL 16</li></ul>",
            content_text="Architecture Overview\nHigh-level architecture.\nTech Stack\n- Frontend: Next.js 15\n- Backend: FastAPI\n- Database: PostgreSQL 16",
            summary="Initial architecture doc"
        )
        db.add(doc3_rev1)
        db.flush()
        doc3.current_revision_id = doc3_rev1.id

        print("  ✓ Documents created (3 with revisions)")

        # ── Workspace ─────────────────────────────────────
        workspace = Workspace(
            name="Acme Engineering",
            slug="acme-engineering",
            description="Main engineering workspace",
            owner_id=user_alice.id
        )
        db.add(workspace)
        db.flush()

        # Link repo to workspace
        repo.workspace_id = workspace.id

        # Link project to workspace
        project.workspace_id = workspace.id

        # Link releases to workspace
        for release in [release_v1, release_v11, release_v09, release_cancelled]:
            release.workspace_id = workspace.id

        # Link milestones to workspace
        milestone_v1.workspace_id = workspace.id
        milestone_v1.release_id = release_v1.id
        milestone_v2.workspace_id = workspace.id
        milestone_v2.release_id = release_v11.id

        db.flush()
        print("  ✓ Workspace created and linked")

        # ── Commit everything ──────────────────────────────
        db.commit()

        # ── RBAC Roles ─────────────────────────────────────
        try:
            from app.rbac.enforcer import assign_role
            assign_role("alice", "owner", "acme-engineering")
            assign_role("bob", "admin", "acme-engineering")
            assign_role("charlie", "member", "acme-engineering")
            print("  ✓ RBAC roles assigned (alice=owner, bob=admin, charlie=member)")
        except Exception as e:
            print(f"  ⚠ RBAC setup skipped: {e}")

        print("\n✅ Seed data created successfully!")
        print("─" * 40)
        print("Test users:")
        print("  alice@example.com / password123")
        print("  bob@example.com / password123")
        print("  charlie@example.com / password123")
        print(f"Repository: {user_alice.username}/{repo.name}")
        print(f"Labels: {len(labels_data)}")
        print(f"Milestones: 2")
        print(f"Groups: 7 (3 epics/themes + 4 features)")
        print(f"Releases: 4 (planned, in_progress, released, cancelled)")
        print(f"Issues: {len(issues_data)}")
        print(f"Project board: 1 (4 columns, 12 cards)")
        print(f"Folders: 3")
        print(f"Documents: 3 (with revision history)")
        print(f"Workspace: 1 (acme-engineering)")

    except Exception as e:
        print(f"\n❌ Error creating seed data: {e}")
        import traceback
        traceback.print_exc()
        db.rollback()
    finally:
        db.close()


if __name__ == "__main__":
    create_seed_data()