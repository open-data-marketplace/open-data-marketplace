"""Local Streamlit workspace for an independent Marketplace MCP agent."""

import asyncio
import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from agent import (
    MAX_HISTORY_PAIRS,
    Connection,
    DemoError,
    DemoSession,
    answer,
    discover,
    provider_config,
    redact,
    submit_review,
    validate_url,
)

# Load only this demo's optional environment file; never read Marketplace's secrets.
load_dotenv(Path(__file__).with_name(".env"), override=False)
st.set_page_config(
    page_title="Open Data Marketplace MCP Agent Demo", page_icon="✳", layout="wide"
)
if "demo" not in st.session_state:
    st.session_state.demo = DemoSession()
session: DemoSession = st.session_state.demo


def invalidate() -> None:
    # Committing an edited credential field immediately removes the previous authority's data.
    session.reset()


def disconnect() -> None:
    # Connections are operation-scoped; disconnect only has in-memory configuration to clear.
    session.reset()
    st.session_state.mcp_token = ""


# Reuse Marketplace palette, typography and radii in scoped, authored classes and keyed containers.
st.html("""
<style>
.demo-brand { display:flex; align-items:center; gap:16px;
 border-bottom:1px solid #747d8560; padding:8px 0 24px; margin-bottom:24px;
 font-family:'Segoe UI',Arial,Helvetica,sans-serif; }
.demo-logo { background:#f39200; color:#101820; border-radius:50%; width:44px; height:44px;
 display:grid; place-items:center; font-weight:700; flex-shrink:0; }
.demo-brand small { opacity:0.8; }
.st-key-connection, .st-key-conversation, .st-key-tools { border-radius:12px; }
.st-key-connection :focus-visible, .st-key-conversation :focus-visible { outline:3px solid #247049; outline-offset:1px; }
/* The chat composer already has a bordered box; a thin ring on it signals focus without a nested frame. */
.st-key-conversation [data-testid="stChatInput"] textarea:focus-visible { outline:none; }
.st-key-conversation [data-testid="stChatInput"] > div:focus-within { box-shadow:0 0 0 1px #247049; }
.st-key-conversation [data-testid="stChatMessage"] { background:#185c3a18; }
.demo-thinking { display:flex; align-items:center; gap:8px; min-height:2rem; opacity:0.8;
 font-family:'Segoe UI',Arial,Helvetica,sans-serif; }
.demo-spinner { width:16px; height:16px; border-radius:50%; flex-shrink:0;
 border:2px solid #24704940; border-top-color:#247049; animation:demo-spin 0.8s linear infinite; }
@keyframes demo-spin { to { transform:rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .demo-spinner { animation-duration:2.4s; } }
.st-key-conversation [data-testid="stChatMessage"]:has([aria-label="Chat message from assistant"]) { background:transparent; }
</style>
<div class="demo-brand"><span class="demo-logo" aria-hidden="true">DM</span><div><strong>Open Data Marketplace</strong><br>
<small>Independent agent workspace</small></div></div>
""")

st.title("Marketplace MCP Agent")
st.caption("External AI agent powered by Marketplace MCP")

# Fields are outside a form so credential edits invalidate state before another chat submission.
with st.container(border=True, key="connection"):
    st.subheader("Connect to Marketplace", anchor=False)
    url_column, token_column = st.columns(2)
    url = url_column.text_input(
        "MCP Server URL",
        value="http://127.0.0.1:8000/mcp/",
        key="mcp_url",
        on_change=invalidate,
    )
    token = token_column.text_input(
        "MCP Access Token",
        type="password",
        key="mcp_token",
        on_change=invalidate,
        help="Use a Marketplace agent token. The generation provider key belongs in the process environment.",
    )
    connect_column, disconnect_column = st.columns(2)
    connect_clicked = connect_column.button("Connect", type="primary", width="stretch")
    disconnect_column.button("Disconnect", on_click=disconnect, width="stretch")
    connection_feedback = st.empty()
    if connect_clicked:
        session.reset()
        session.state = "Connecting"
        connection_feedback.info("Connecting…")
        try:
            connection = Connection(
                validate_url(url, os.getenv("DEMO_TRUSTED_MCP_ORIGINS", "")), token
            )
            connection.headers()
            with st.spinner("Initializing MCP and discovering tools…"):
                session.tools = asyncio.run(discover(connection))
            session.connection = connection
            session.state = "Connected"
            session.activity = [
                "Connected to Marketplace MCP",
                f"Discovered {len(session.tools)} tools",
            ]
        except DemoError as error:
            session.state = error.state
            st.error(str(error))
    connection_feedback.markdown(f"**Connection status: {session.state}**")
    st.caption("Access is governed by the connected Marketplace token.")
    if session.connection:
        st.caption(
            "Token accepted. Only tools granted to this agent are listed; Marketplace still checks grants and domain scope on every tool invocation."
        )

chat_column, tools_column = st.columns([3, 1], gap="large")
with tools_column:
    with st.container(border=True, key="tools"):
        st.subheader(f"Available MCP Tools ({len(session.tools)})", anchor=False)
        st.caption(
            "Tools granted to this agent token. Domain scope still applies on every call."
        )
        if not session.tools:
            st.caption("Connect to discover Marketplace capabilities.")
        for tool in session.tools:
            with st.expander(str(tool["name"])):
                st.text(str(tool["description"]))
                st.caption(
                    "Available to this demo; server grants still apply. Requests require confirmation."
                    if tool["enabled"]
                    else "Excluded from execution by the demo policy."
                )
                st.json(tool["schema"], expanded=False)
    with st.expander("Agent Activity", expanded=True):
        activity_view = st.empty()


def show_activity(message: str | None = None) -> None:
    # Receipts contain tool names and outcomes, never arguments, results, or authentication details.
    if message:
        session.activity.append(message)
        session.activity[:] = session.activity[-40:]
    activity_view.text("\n".join(session.activity) or "No agent activity yet.")


show_activity()
with chat_column, st.container(border=True, key="conversation"):
    st.header("Ask your data marketplace", anchor=False)
    st.caption("Find trusted data. Understand it. Put it to work.")
    empty_hint = st.empty()
    if not session.history:
        empty_hint.caption(
            "Connect, then ask about Data Products, Business Terms, Use Cases or their relationships."
        )
    # Reserve messages above the composer so streamed answers appear in conversation order.
    messages = st.container()
    with messages:
        for message in session.history:
            avatar = (
                ":material/person:"
                if message["role"] == "user"
                else ":material/auto_awesome:"
            )
            with st.chat_message(message["role"], avatar=avatar):
                st.markdown(message["content"])
    # Render the actual saved review before enabling a human-confirmed MCP submission.
    if session.pending_review and session.connection:
        review = session.pending_review
        with st.container(border=True):
            st.subheader("Review access request", anchor=False)
            st.write("Use case: " + review["summary"]["use_case_name"])
            for product in review["summary"]["products"]:
                st.write(
                    f"**{product['name']}** · Approval owner: {product['owner_name']}"
                )
            info = review["information"]
            st.write("**Purpose:** " + info["purpose"])
            st.write("**Justification:** " + info["justification"])
            st.write(
                f"**Dates:** {info['start_date']} → {info.get('end_date') or 'No end date'}"
            )
            st.caption(
                "Submitting sends this external agent’s request to the product owner. Access is not provisioned."
            )
            confirm, cancel = st.columns(2)
            if confirm.button("Confirm and submit request", type="primary"):
                try:
                    session.receipt = asyncio.run(
                        submit_review(
                            session.connection, review["request_key"], show_activity
                        )
                    )
                    session.pending_review = None
                    show_activity("Request submitted · awaiting product-owner approval")
                    st.rerun()
                except DemoError as error:
                    # Keep the durable review key for safe retry after an uncertain network response.
                    if error.state == "Authentication failed":
                        session.reset()
                        session.state = "Connection expired"
                        st.session_state.failure_notice = str(error)
                        st.rerun()
                    st.error(str(error))
            if cancel.button("Dismiss review"):
                session.pending_review = None
                st.rerun()
    if session.receipt:
        receipt = session.receipt
        # A replay may return an owner decision made since the first submission attempt.
        status = receipt.get("status", "proposed")
        label = (
            "awaiting product-owner approval"
            if status == "proposed"
            else f"status: {status}"
        )
        st.success(f"{receipt['reference']} submitted · {label}")
        st.write(
            "Products: " + ", ".join(p["name"] for p in receipt["summary"]["products"])
        )
        st.caption(
            "Requested by the connected external agent through MCP. Access provisioned: No."
        )
        # Relative Marketplace routes cannot open correctly on the standalone demo origin.
        if str(receipt.get("contract_url", "")).startswith(("https://", "http://")):
            st.link_button("View submitted contract", receipt["contract_url"])
    configured = True
    try:
        provider_config()
    except DemoError as error:
        configured = False
        st.warning(str(error))
    question = st.chat_input(
        "Ask about data products, definitions or use cases…",
        disabled=session.connection is None or not configured,
        max_chars=4000,
    )
    if question and session.connection:
        # Mask accidental pasted credentials before showing or retaining the question.
        question = redact(
            question,
            session.connection.token,
            os.getenv("OPENAI_API_KEY", ""),
            os.getenv("AZURE_OPENAI_API_KEY", ""),
        )
        empty_hint.empty()
        with messages, st.chat_message("user", avatar=":material/person:"):
            st.markdown(question)
        with messages, st.chat_message("assistant", avatar=":material/auto_awesome:"):
            output = st.empty()
            # Show a waiting indicator until the first streamed words replace it.
            output.html(
                '<div class="demo-thinking" role="status">'
                '<span class="demo-spinner" aria-hidden="true"></span>Thinking…</div>'
            )
            try:
                response = asyncio.run(
                    answer(
                        session.connection,
                        session.history,
                        question,
                        show_activity,
                        output.markdown,
                        lambda review: setattr(session, "pending_review", review),
                    )
                )
                output.markdown(response)
                session.history.extend(
                    [
                        {"role": "user", "content": question},
                        {"role": "assistant", "content": response},
                    ]
                )
                session.history[:] = session.history[-MAX_HISTORY_PAIRS * 2 :]
                if session.pending_review:
                    st.rerun()
            except DemoError as error:
                output.empty()
                # A denied/expired credential must not keep previous authorized answers on screen.
                # A single denied tool call keeps the connection, token and conversation.
                if error.state in {"Authentication failed", "Connection failed"}:
                    session.reset()
                    session.state = (
                        "Connection expired"
                        if error.state == "Authentication failed"
                        else error.state
                    )
                    st.session_state.failure_notice = str(error)
                    st.rerun()
                st.error(str(error))
    st.caption(
        "Answers use authorized Marketplace metadata. Tool data is sent to the configured generation provider; SDK tracing is disabled."
    )
if "failure_notice" in st.session_state:
    st.error(st.session_state.pop("failure_notice"))
