"""Seed a disposable local/CI SQLite database for Playwright and performance smoke runs.

Safety: only SQLite is accepted; refuses ENVIRONMENT=production and any database
path/name that looks like production. Intended for CI and local test stacks,
never for real data. Re-running is idempotent for the account/project and only
adds base records when the project has no master joints yet.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

DANGEROUS_PATH = re.compile(r"(^|[\\/_.-])(prod|production|live)([\\/_.-]|$)", re.I)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed disposable E2E/perf SQLite data")
    parser.add_argument("--sqlite", type=Path, help="SQLite file path (sets SQLITE_PATH before app import)")
    parser.add_argument("--email", default="e2e@example.test")
    parser.add_argument("--password", default="E2E-Pass-2026!")
    parser.add_argument("--project-name", default="E2E Structure Project")
    parser.add_argument("--project-code", default="E2E-STRUCT")
    parser.add_argument("--bulk", type=int, default=0, help="extra materials/joints for perf smoke")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    environment = os.getenv("ENVIRONMENT", "development").strip().lower()
    if environment == "production":
        print("REFUSED: seed_e2e must not run with ENVIRONMENT=production", file=sys.stderr)
        return 2

    if args.sqlite is not None:
        db_path = args.sqlite.expanduser().resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        os.environ["SQLITE_PATH"] = str(db_path)
    else:
        db_path = Path(os.getenv("SQLITE_PATH", str(BACKEND_ROOT / "e2e-data" / "e2e.db"))).resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("SQLITE_PATH", str(db_path))

    if DANGEROUS_PATH.search(str(db_path)):
        print(f"REFUSED: database path looks production-like: {db_path}", file=sys.stderr)
        return 2
    os.environ["DB_TYPE"] = "sqlite"
    os.environ.setdefault("SECRET_KEY", "e2e-seed-not-a-secret")
    os.environ.setdefault("DEFAULT_ADMIN_PASSWORD", "E2E-Admin-Seed-Pass-42!")
    os.environ.setdefault("DEEPSEEK_API_KEY", "")
    os.environ.setdefault("AI_API_KEY", "")

    from app.auth import get_password_hash
    from app.database import Base, SessionLocal, engine
    from app.models import (
        NDTTypes,
        Project,
        StructureFinalInspection,
        StructureFitUpInspection,
        StructureMasterJointList,
        StructureMaterialRegister,
        StructureNDTRequest,
        StructureNDTStatusRecord,
        User,
        UserRole,
        WelderRegister,
        WPSRegister,
        user_projects,
    )

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.email).first()
        if user is None:
            user = User(
                email=args.email,
                hashed_password=get_password_hash(args.password),
                full_name="E2E User",
                role=UserRole.ADMIN,
                is_active=True,
                password_change_required=False,
            )
            db.add(user)
            db.flush()
        else:
            user.hashed_password = get_password_hash(args.password)
            user.role = UserRole.ADMIN
            user.is_active = True
            user.password_change_required = False
            db.add(user)

        project = db.query(Project).filter(Project.code == args.project_code).first()
        if project is None:
            project = Project(
                name=args.project_name,
                code=args.project_code,
                description="Disposable E2E/performance project",
                project_type="structure",
                owner_id=user.id,
            )
            db.add(project)
            db.flush()
        else:
            project.name = args.project_name
            project.project_type = "structure"
            project.owner_id = user.id
            db.add(project)

        link = db.execute(
            user_projects.select().where(
                user_projects.c.user_id == user.id,
                user_projects.c.project_id == project.id,
            )
        ).first()
        if link is None:
            db.execute(user_projects.insert().values(user_id=user.id, project_id=project.id))

        existing_joints = db.query(StructureMasterJointList).filter(
            StructureMasterJointList.project_id == project.id
        ).count()
        if existing_joints == 0:
            db.add_all([
                WPSRegister(project_id=project.id, wps_no="WPS-100", process="GTAW", status="active"),
                WelderRegister(project_id=project.id, welder_no="W-100", weld_process="GTAW", status="active"),
            ])
            material = StructureMaterialRegister(
                project_id=project.id,
                piece_mark_no="PM-001",
                material_type="Plate",
                grade="S355",
                thickness="12",
                heat_no="H-001",
                material_report_no="MR-001",
                inspection_status="accepted",
            )
            master = StructureMasterJointList(
                project_id=project.id,
                joint_no="J-101",
                draw_no="D-001",
                structure_category="COL",
                page_no="1",
                drawing_rev="A",
                block_no="B-1",
            )
            db.add_all([material, master])
            db.flush()
            fitup = StructureFitUpInspection(
                project_id=project.id,
                master_joint_id=master.id,
                joint_no="J-101",
                draw_no="D-001",
                structure_category="COL",
                page_no="1",
                drawing_rev="A",
                block_no="B-1",
                part1_piece_mark_no="PM-001",
                fit_up_report_no="FIT-001",
                fit_up_result="accepted",
            )
            db.add(fitup)
            db.flush()
            final = StructureFinalInspection(
                project_id=project.id,
                fitup_id=fitup.id,
                joint_no="J-101",
                draw_no="D-001",
                structure_category="COL",
                page_no="1",
                block_no="B-1",
                final_report_no="FIN-001",
                final_result="accepted",
                wps_no="WPS-100",
                welder_no="W-100",
            )
            db.add(final)
            db.flush()
            db.add_all([
                StructureNDTRequest(
                    project_id=project.id,
                    final_id=final.id,
                    joint_no="J-101",
                    draw_no="D-001",
                    structure_category="COL",
                    page_no="1",
                    drawing_rev="A",
                    block_no="B-1",
                    ndt_type=NDTTypes.RT,
                    ndt_report_no="RT-REPORT-0001",
                    status="pending",
                    welder_no="W-100",
                ),
                StructureNDTStatusRecord(
                    project_id=project.id,
                    final_id=final.id,
                    joint_no="J-101",
                    draw_no="D-001",
                    structure_category="COL",
                    page_no="1",
                    drawing_rev="A",
                    block_no="B-1",
                    ndt_type="RT",
                    ndt_report_no="RT-REPORT-0001",
                    ndt_result="accepted",
                    welder_no="W-100",
                ),
            ])

        bulk = max(0, args.bulk)
        if bulk:
            existing_bulk_joints = db.query(StructureMasterJointList).filter(
                StructureMasterJointList.project_id == project.id,
                StructureMasterJointList.joint_no.like("BULK-J-%"),
            ).count()
            if existing_bulk_joints < bulk:
                existing_bulk_materials = db.query(StructureMaterialRegister).filter(
                    StructureMaterialRegister.project_id == project.id,
                    StructureMaterialRegister.piece_mark_no.like("BULK-PM-%"),
                ).count()
                if existing_bulk_materials < bulk:
                    db.add_all([
                        StructureMaterialRegister(
                            project_id=project.id,
                            piece_mark_no=f"BULK-PM-{i:04d}",
                            material_type="Plate",
                            grade="S355",
                            thickness="12",
                            heat_no=f"H-{i:04d}",
                            inspection_status="accepted",
                        )
                        for i in range(1, bulk + 1)
                    ])
                if existing_bulk_joints < bulk:
                    db.add_all([
                        StructureMasterJointList(
                            project_id=project.id,
                            joint_no=f"BULK-J-{i:04d}",
                            draw_no=f"BULK-D-{i:04d}",
                            structure_category="COL",
                            page_no="1",
                            drawing_rev="A",
                            block_no=f"B-{i:04d}",
                        )
                        for i in range(1, bulk + 1)
                    ])

        db.commit()
        project_id = project.id
        project_code = project.code
        project_name = project.name
        counts = {
            "users": db.query(User).count(),
            "projects": db.query(Project).count(),
            "master_joints": db.query(StructureMasterJointList).filter(StructureMasterJointList.project_id == project_id).count(),
            "materials": db.query(StructureMaterialRegister).filter(StructureMaterialRegister.project_id == project_id).count(),
        }
    finally:
        db.close()

    print(json.dumps({
        "seeded": True,
        "sqlite": str(db_path),
        "email": args.email,
        "project_id": project_id,
        "project_code": project_code,
        "project_name": project_name,
        "counts": counts,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
