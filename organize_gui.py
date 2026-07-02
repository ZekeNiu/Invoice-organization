from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

import organize
from ocr_support import ocr_status


st.set_page_config(page_title="发票整理审核台", layout="wide")


def make_app() -> organize.App:
    return organize.make_app(dry_run=False)


def plan_dataframe(plan: dict[str, Any]) -> pd.DataFrame:
    rows = list(plan.get("items", []))
    if not rows:
        return pd.DataFrame(columns=[
            "selected", "source_path", "target_folder", "target_name", "target_path",
            "category", "confidence", "business_date", "invoice_number", "amount", "reasons"
        ])
    df = pd.DataFrame(rows)
    if "reasons" in df.columns:
        df["reasons"] = df["reasons"].apply(lambda value: "；".join(value) if isinstance(value, list) else str(value))
    if "cities" in df.columns:
        df["cities"] = df["cities"].apply(lambda value: "、".join(value) if isinstance(value, list) else str(value))
    return df


def dataframe_to_plan(original_plan: dict[str, Any], df: pd.DataFrame) -> dict[str, Any]:
    items = []
    for row in df.to_dict("records"):
        row["selected"] = bool(row.get("selected", True))
        row["score"] = int(row.get("score", 0) or 0)
        row["duplicate"] = bool(row.get("duplicate", False))
        reasons = row.get("reasons", "")
        if isinstance(reasons, str):
            row["reasons"] = [x for x in reasons.split("；") if x]
        cities = row.get("cities", "")
        if isinstance(cities, str):
            row["cities"] = [x for x in cities.split("、") if x]
        if row.get("project_dir"):
            row["target_path"] = str(organize.folder_path(Path(row["project_dir"]), row.get("target_folder", "其他")) / row.get("target_name", ""))
        items.append(row)
    plan = dict(original_plan)
    plan["items"] = items
    return plan


def save_preview(plan: dict[str, Any]) -> Path:
    app = make_app()
    target = app.base_dir / "previews" / "gui_latest.json"
    organize.write_json_file(target, plan)
    return target


def run_files() -> list[Path]:
    app = make_app()
    run_dir = app.base_dir / "organize_runs"
    if not run_dir.exists():
        return []
    return sorted(run_dir.glob("run_*.json"), reverse=True)


st.title("发票整理审核台")
app = make_app()

with st.sidebar:
    st.caption("基础目录")
    st.code(str(app.base_dir))
    status = ocr_status(app.cfg.get("ocr", {}))
    st.caption("OCR")
    st.write({
        "enabled": status["enabled"],
        "env": status["env_name"],
        "available": status["env_available"],
    })
    st.caption("流程")
    st.write("扫描预览 -> 修改确认 -> 执行归档 -> 可回滚")

tab_preview, tab_runs, tab_settings = st.tabs(["扫描预览", "历史与回滚", "设置"])

with tab_preview:
    col_scan, col_save = st.columns([1, 1])
    with col_scan:
        if st.button("扫描本地票据", type="primary"):
            st.session_state["plan"] = organize.build_plan(app)
    with col_save:
        if "plan" in st.session_state and st.button("保存预览 JSON"):
            target = save_preview(st.session_state["plan"])
            st.success(f"已保存：{target}")

    plan = st.session_state.get("plan")
    if not plan:
        st.info("点击“扫描本地票据”生成结构化预览。")
    else:
        df = plan_dataframe(plan)
        st.write(f"发现 {len(df)} 个待处理项目。")
        edited = st.data_editor(
            df,
            use_container_width=True,
            hide_index=True,
            num_rows="fixed",
            column_config={
                "selected": st.column_config.CheckboxColumn("确认"),
                "source_path": st.column_config.TextColumn("源文件", disabled=True),
                "target_folder": st.column_config.TextColumn("目标目录"),
                "target_name": st.column_config.TextColumn("目标文件名"),
                "target_path": st.column_config.TextColumn("目标完整路径", disabled=True),
                "category": st.column_config.TextColumn("分类", disabled=True),
                "confidence": st.column_config.TextColumn("置信度", disabled=True),
                "business_date": st.column_config.TextColumn("业务日期", disabled=True),
                "invoice_number": st.column_config.TextColumn("发票号", disabled=True),
                "amount": st.column_config.TextColumn("金额", disabled=True),
                "reasons": st.column_config.TextColumn("原因", disabled=True),
            },
        )
        st.session_state["edited_plan"] = dataframe_to_plan(plan, edited)
        selected_count = sum(1 for item in st.session_state["edited_plan"].get("items", []) if item.get("selected", True))
        st.write(f"已确认 {selected_count} 项。")
        if st.button("执行确认项", type="primary", disabled=selected_count == 0):
            run = organize.execute_plan(app, st.session_state["edited_plan"])
            errors = [x for x in run.get("actions", []) if x.get("status") == "error"]
            if errors:
                st.error(f"执行完成，但有 {len(errors)} 个错误。")
            else:
                st.success(f"执行完成：{run.get('run_id')}")
            st.json(run)

with tab_runs:
    files = run_files()
    if not files:
        st.info("还没有运行清单。")
    else:
        labels = [str(path) for path in files]
        selected = st.selectbox("选择运行清单", labels)
        if selected:
            run = organize.load_json_file(Path(selected))
            st.json(run)
            if st.button("回滚这次运行", type="primary"):
                report = organize.rollback_run(run)
                report_path = Path(selected).with_suffix(".rollback.json")
                organize.write_json_file(report_path, report)
                st.warning(f"回滚报告已保存：{report_path}")
                st.json(report)

with tab_settings:
    st.subheader("当前配置摘要")
    st.write("真实配置文件不会上传到 GitHub。修改配置仍建议编辑本地 config.json。")
    st.json({
        "email_configured": bool(app.cfg.get("email")),
        "sub_folders": app.sub_folders,
        "management_folders": app.management_folders,
        "ocr": ocr_status(app.cfg.get("ocr", {})),
    })
