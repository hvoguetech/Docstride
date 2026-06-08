#!/usr/bin/env python3
"""Setup database: create tables directly and seed data."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def main():
    print("Setting up GitHub Projects Clone database...")

    from app.core.database import engine, Base

    # Import all models so they register with Base.metadata
    from app.models import (
        User, Repository, Issue, Label, Milestone, Comment,
        Group, Release, Project, ProjectColumn, ProjectCard,
        Folder, Document, DocumentRevision, FileAsset, FileVersion,
    )

    print("Dropping existing tables...")
    Base.metadata.drop_all(bind=engine)

    print("Creating all tables...")
    Base.metadata.create_all(bind=engine)
    print("Tables created successfully!")

    # Run seed
    print("\nSeeding data...")
    from seed import create_seed_data
    create_seed_data()

    print("\nYou can now run the development server:")
    print("  python run-dev.py")

if __name__ == "__main__":
    main()