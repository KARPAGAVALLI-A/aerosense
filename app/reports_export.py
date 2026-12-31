"""Real SQLite-backed CSV and PDF report exporters for AeroSense."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any


def build_runs_csv(summary: dict[str, Any]) -> bytes:
    """Generate a UTF-8 CSV report from real SQLite analysis runs."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "run_id",
        "type",
        "filename",
        "created_at",
        "objects_count",
        "frames_processed",
        "nearest_distance_m",
        "very_close_count",
        "medium_count",
        "far_count",
        "unreliable_count",
        "alerts_count",
        "processing_fps",
        "focal_length_px",
    ])
    for r in summary.get("runs", []):
        writer.writerow([
            r.get("id", ""),
            r.get("run_type", ""),
            r.get("filename", ""),
            r.get("created_label", ""),
            r.get("objects_count", 0),
            r.get("frames_processed", 0),
            r.get("nearest_distance_m", ""),
            r.get("very_close_count", 0),
            r.get("medium_count", 0),
            r.get("far_count", 0),
            r.get("unreliable_count", 0),
            r.get("alerts_count", 0),
            r.get("processing_fps", 0),
            r.get("focal_length_px", 800),
        ])
    return buf.getvalue().encode("utf-8")


def build_runs_pdf(summary: dict[str, Any]) -> bytes:
    """Generate a clean executive PDF report using ReportLab from real SQLite records."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.6 * cm,
        bottomMargin=1.6 * cm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AeroTitle",
        parent=styles["Heading1"],
        fontSize=18,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "AeroSub",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=14,
    )
    h2_style = ParagraphStyle(
        "AeroH2",
        parent=styles["Heading2"],
        fontSize=12,
        textColor=colors.HexColor("#1d4ed8"),
        spaceBefore=12,
        spaceAfter=6,
    )

    elements: list[Any] = [
        Paragraph("AeroSense — Analytics &amp; Detection Report", title_style),
        Paragraph(
            f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M')} · "
            "Prototype: monocular distances are approximate estimates (not LiDAR depth).",
            sub_style,
        ),
    ]

    # Overview table
    kpi_data = [
        ["Total Runs", "Image / Video", "Objects Detected/Tracked", "Frames Processed", "Total Alerts"],
        [
            str(summary.get("total_runs", 0)),
            f"{summary.get('image_runs', 0)} / {summary.get('video_runs', 0)}",
            str(summary.get("total_tracked", 0)),
            str(summary.get("total_frames", 0)),
            str(summary.get("total_alerts", 0)),
        ],
    ]
    kpi_table = Table(kpi_data, colWidths=[3.2 * cm, 3.3 * cm, 4.5 * cm, 3.5 * cm, 3.0 * cm])
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("FONTSIZE", (0, 1), (-1, 1), 11),
        ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#f8fafc")),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    elements.append(kpi_table)
    elements.append(Spacer(1, 0.4 * cm))

    # Runs History
    elements.append(Paragraph("Analysis History", h2_style))
    runs = summary.get("runs", [])
    if runs:
        rows = [["Type", "File", "Date", "Objects", "Nearest", "Alerts", "FPS"]]
        for r in runs[:40]:
            nearest = (
                f"~{float(r['nearest_distance_m']):.2f} m"
                if r.get("nearest_distance_m") is not None
                else "N/A"
            )
            rows.append([
                str(r.get("run_type", "")).upper(),
                str(r.get("filename", ""))[:28],
                str(r.get("created_label", "")),
                str(r.get("objects_count", 0)),
                nearest,
                str(r.get("alerts_count", 0)),
                f"{float(r.get('processing_fps', 0)):.1f}" if r.get("run_type") == "video" else "—",
            ])
        rt = Table(rows, colWidths=[1.6 * cm, 5.2 * cm, 3.2 * cm, 1.8 * cm, 2.2 * cm, 1.6 * cm, 1.8 * cm])
        rt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eff6ff")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        elements.append(rt)
    else:
        elements.append(Paragraph("No real analysis runs have been recorded yet.", styles["Normal"]))

    doc.build(elements)
    return buf.getvalue()
