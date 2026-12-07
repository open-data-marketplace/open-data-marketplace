"""Opt-in real browser checks over fixture-owned PostgreSQL, API and HTTP provider."""

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import cast
from urllib.request import urlopen

import pytest
from sqlalchemy import text

from app.core.security import create_session_token
from app.source_systems.jobs import enqueue_source_sync
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_concurrency import workers

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_UNITY_CONCURRENCY_BROWSER") != "1",
    reason="explicit local Playwright operational validation",
)

BROWSER = r"""
const {chromium}=require(process.env.REPO+'/client/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,channel:'chrome'});
 const context=await browser.newContext({viewport:process.env.SCENARIO==='cancel-mobile'?{width:390,height:844}:{width:1440,height:900}});
 await context.addCookies([{name:'marketplace_session',value:process.env.FIXTURE_TOKEN,url:process.env.BASE}]);
 const page=await context.newPage();page.setDefaultTimeout(30000);
 async function settleMobile(){
   // Native dialog geometry and theme paint must settle after a viewport change before visual assertions.
   await page.waitForTimeout(250);
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
   if(await page.locator('dialog[open]').count()!==1)throw Error('Expected one active scan dialog');
   // Restore the modal's initial keyboard position instead of capturing native scroll carried from desktop focus.
   await page.getByRole('button',{name:'Close Metadata scan progress',exact:true}).focus();
   await page.getByRole('dialog',{name:'Metadata scan progress'}).evaluate(dialog=>{dialog.scrollTop=0});
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
   const bounds=await page.getByRole('dialog',{name:'Metadata scan progress'}).boundingBox();
   if(!bounds||bounds.y<0||bounds.y+bounds.height>page.viewportSize().height+1)throw Error('Mobile dialog outside viewport');
   const footer=await page.getByRole('button',{name:'Close',exact:true}).last().boundingBox();
   if(!footer||footer.y+footer.height>page.viewportSize().height)throw Error('Mobile close action outside viewport');
   const heading=await page.getByRole('heading',{name:'Metadata scan progress',exact:true}).boundingBox();
   if(!heading||heading.y<bounds.y)throw Error('Mobile dialog heading hidden');
 }
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const route=process.env.BASE+'/#admin/technical-metadata/source-systems/'+process.env.SOURCE;
 if(process.env.SCENARIO==='cancel-mobile')await page.emulateMedia({colorScheme:'dark'});
 if(process.env.SCENARIO==='partial'){
   // Open the completed-result case at its actual mobile viewport rather than carrying desktop native-dialog scroll.
   await page.setViewportSize({width:390,height:844});await page.emulateMedia({colorScheme:'dark'});
 }
 await page.goto(route);
 await page.getByRole('button',{name:'In Progress',exact:true}).first().click();
 await page.getByRole('heading',{name:'Catalog discovery',exact:true}).waitFor();
 // Performance is a compact disclosure; missing fixture delivery remains explicit, never a fabricated zero.
 await page.getByText('Scan performance',{exact:true}).click();
 await page.getByText('Elapsed wall time',{exact:true}).waitFor();
 await page.getByText(/Phase timers overlap/).waitFor();
 await page.getByText('Elapsed wall time',{exact:true}).scrollIntoViewIfNeeded();
 await page.screenshot({path:process.env.OUT+'/'+process.env.SCENARIO+'-performance-'+page.viewportSize().width+'.png',fullPage:false,animations:'disabled'});
 await page.getByText('Scan performance',{exact:true}).click();
 if(process.env.SCENARIO==='cancel-mobile'){
   // A fresh native mobile dialog validates cancellation without carrying a desktop compositor surface.
   await page.getByText(/3 catalogs/).waitFor();
   await page.getByRole('button',{name:'Cancel scan',exact:true}).click();
   await page.getByRole('dialog',{name:'Metadata scan progress'}).getByRole('status').filter({hasText:'Cancelled'}).waitFor();
   await settleMobile();
   await page.screenshot({path:process.env.OUT+'/cancelled-mobile-dark.png',fullPage:false,animations:'disabled'});
 }else if(process.env.SCENARIO==='cancel'){
   await page.getByText(/3 catalogs/).waitFor();
   await page.getByRole('button',{name:'Cancel scan',exact:true}).focus();
   await page.screenshot({path:process.env.OUT+'/aggregate-desktop.png',fullPage:false,animations:'disabled'});
   await page.setViewportSize({width:1024,height:768});
   await page.waitForTimeout(200);
   const tabletBounds=await page.getByRole('dialog',{name:'Metadata scan progress'}).boundingBox();
   if(!tabletBounds||tabletBounds.x<0||tabletBounds.x+tabletBounds.width>1024||tabletBounds.y+tabletBounds.height>768)throw Error('Tablet dialog overflow');
   await page.screenshot({path:process.env.OUT+'/aggregate-tablet-light.png',fullPage:false,animations:'disabled'});
   await page.setViewportSize({width:1440,height:900});
   await page.getByRole('button',{name:'Close',exact:true}).last().click();
   await page.reload();
   await page.getByRole('button',{name:'In Progress',exact:true}).first().click();
   await page.getByText(/3 catalogs/).waitFor();
   await page.setViewportSize({width:390,height:844});await page.emulateMedia({colorScheme:'dark'});
   await settleMobile();
   await page.screenshot({path:process.env.OUT+'/revisit-mobile-dark.png',fullPage:false,animations:'disabled'});
   await page.getByRole('button',{name:'Cancel scan',exact:true}).click();
   await page.getByRole('dialog',{name:'Metadata scan progress'}).getByRole('status').filter({hasText:'Cancelled'}).waitFor();
   await page.waitForTimeout(750);
   await settleMobile();
   await page.screenshot({path:process.env.OUT+'/cancelled-mobile-dark.png',fullPage:false,animations:'disabled'});
   require('node:fs').writeFileSync(process.env.OUT+'/cancelled-geometry.json',JSON.stringify(await page.evaluate(()=>{
     const dialog=document.querySelector('dialog[open]');const heading=dialog.querySelector('h2');
     return {scrollY:window.scrollY,scrollTop:dialog.scrollTop,dialog:dialog.getBoundingClientRect().toJSON(),heading:heading.getBoundingClientRect().toJSON()};
   }),null,2));
   await page.reload();
   const response=await page.request.get(process.env.BASE+'/api/source-systems/'+process.env.SOURCE+'/sync-runs/'+process.env.RUN+'/progress');
   const data=await response.json();if(data.status!=='cancelled')throw Error('Cancellation not durable on reload');
   // Managers can edit only validated next-run limits; the same screen is checked at real mobile/desktop sizes.
   await page.goto(route+'/settings');
   await page.getByRole('button',{name:'Edit source system',exact:true}).click();
   // The shared saved-source editor now opens on general information before connection settings.
   await page.getByRole('button',{name:'Next',exact:true}).click();
   await page.locator('.connector-advanced > summary').click();
   await page.getByText('Advanced request limits',{exact:true}).click();
   await page.getByLabel('Request starts per second',{exact:true}).fill('0');
   await page.getByText('Enter a finite rate from 0.1 to 1000.',{exact:true}).waitFor();
   await page.getByLabel('Request starts per second',{exact:true}).fill('25');
   if(await page.getByLabel('Request starts per second',{exact:true}).getAttribute('aria-invalid')==='true')throw Error('Valid rate rejected');
   await page.screenshot({path:process.env.OUT+'/request-settings-mobile-dark.png',fullPage:false,animations:'disabled'});
   await page.setViewportSize({width:1440,height:900});await page.emulateMedia({colorScheme:'light'});
   await page.getByLabel('Request starts per second',{exact:true}).scrollIntoViewIfNeeded();
   await page.waitForTimeout(250);
   await page.screenshot({path:process.env.OUT+'/request-settings-desktop-light.png',fullPage:false,animations:'disabled'});
   const path='/api/source-systems/'+process.env.SOURCE+'/connection';
   const original=(await (await page.request.get(process.env.BASE+path)).json()).connection_options_json;
   const saved=await page.request.patch(process.env.BASE+path,{headers:{'X-Marketplace-CSRF':'1'},data:{connection_options_json:{...original,request_starts_per_second:25}}});
   if(saved.status()!==200)throw Error('Manager rate update rejected');
   const invalid=await page.request.patch(process.env.BASE+path,{headers:{'X-Marketplace-CSRF':'1'},data:{connection_options_json:{...original,request_starts_per_second:0}}});
   if(invalid.status()!==422)throw Error('Invalid rate accepted');
   await page.request.patch(process.env.BASE+path,{headers:{'X-Marketplace-CSRF':'1'},data:{connection_options_json:original}});
   await page.goto(route);

 }else if(process.env.SCENARIO==='completion'){
   await page.getByRole('dialog',{name:'Metadata scan progress'}).getByRole('status').filter({hasText:'Scan completion queued'}).waitFor();
   await page.getByRole('region',{name:'Scan completion'}).getByText('Coverage validation',{exact:true}).waitFor();
   await page.getByText('Required completion work is still pending.',{exact:true}).waitFor();
   await page.screenshot({path:process.env.OUT+'/completion-queued-desktop.png',fullPage:false,animations:'disabled'});
   await page.getByRole('button',{name:'Close',exact:true}).last().click();
   await page.reload();
   await page.getByRole('button',{name:'In Progress',exact:true}).first().click();
   await page.getByText('Required completion work is still pending.',{exact:true}).waitFor();
   await page.setViewportSize({width:390,height:844});await page.emulateMedia({colorScheme:'dark'});
   await settleMobile();
   await page.screenshot({path:process.env.OUT+'/completion-queued-mobile-dark.png',fullPage:false,animations:'disabled'});
   if(!await page.getByRole('button',{name:'Close',exact:true}).last().isVisible())throw Error('Completion dialog footer hidden');
 }else{
   await page.getByRole('dialog',{name:'Metadata scan progress'}).getByRole('status').filter({hasText:'Partially completed'}).waitFor();
   await page.getByText('Some catalogs are incomplete.',{exact:false}).waitFor();
   await settleMobile();
   await page.screenshot({path:process.env.OUT+'/partial-mobile-dark.png',fullPage:false,animations:'disabled'});
   await page.setViewportSize({width:1920,height:1080});await page.emulateMedia({colorScheme:'light'});
   await page.waitForTimeout(250);
   await page.screenshot({path:process.env.OUT+'/partial-desktop.png',fullPage:false,animations:'disabled'});
 }
 if(await page.getByRole('dialog',{name:'Metadata scan progress'}).count()){
 const bounds=await page.getByRole('dialog',{name:'Metadata scan progress'}).boundingBox();
 if(!bounds||bounds.width>page.viewportSize().width)throw Error('Dialog overflow');
 }
 if(await page.locator('progress[value]').count())throw Error('Fabricated progress percentage');
 if(errors.length)throw Error(errors.join(';'));
 await browser.close();console.log('PASS '+process.env.SCENARIO);
})().catch(e=>{console.error(e.message);process.exit(1)});
"""

COMPLETION_WORKER = """
import sys,time
from app.core.database import model_registry
from app.core.database.session import SessionLocal
from app.core.config import JobSettings
from app.unity_catalog.sync import finalization
from app.source_systems.execution_lease import ScanCancelled
from app.source_systems.jobs import process_next_sync
from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import StagedDiscovery
original=finalization.coverage_unit
def pause(store):
    # Pause only after a real durable coverage unit; the ordinary shutdown handler queues recovery.
    original(store)
    raise ScanCancelled()
finalization.coverage_unit=pause
for _ in range(500):
    process_next_sync(settings=JobSettings(unity_discovery_mode='staged',stale_run_seconds=60))
    with SessionLocal() as db:
        run=db.get_one(SourceSystemSyncRun,int(sys.argv[1]))
        state=db.get(StagedDiscovery,run.id)
        if run.status=='queued' and state and state.finalization.get('phase')=='coverage':
            assert state.finalization['applied'] and not state.finalization['required_complete']
            break
    time.sleep(.01)
else:raise SystemExit('No committed finalization checkpoint')
"""


def free_port():
    # Temporary services never replace or restart the developer's retained benchmark services.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ready(url, process):
    # Startup is bounded and fails on an exited API/Vite rather than accepting an unrelated service.
    for _ in range(150):
        assert process.poll() is None, "Fixture service exited"
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.1)
    raise AssertionError("Fixture service did not become ready")


def test_catalog_progress_cancellation_reload_and_partial_failure(world, tmp_path):
    # Real API/SSE and Playwright use a signed fixture administrator session, never a user's stored credentials.
    repo = Path(__file__).resolve().parents[3]
    output = Path(
        os.environ.get("UNITY_CONCURRENCY_BROWSER_OUTPUT", str(tmp_path / "evidence"))
    ).resolve()
    output.mkdir(parents=True, exist_ok=True)
    db, _, admin, source, _ = world
    api_port, vite_port = free_port(), free_port()
    services = []
    log_files = []
    with provider(world) as state:
        state["catalogs"] = ["main", "secondary", "third"]
        cast(dict[str, object], state)["before_request"] = lambda path: time.sleep(0.5)
        schema = db.scalar(text("SELECT current_schema()"))
        db.rollback()
        env = dict(
            os.environ,
            DB_NAME="marketplace_test",
            PGOPTIONS=f"-csearch_path={schema}",
            SYNC_WORKER_AUTOSTART="false",
            AI_MAPPING_WORKER_AUTOSTART="false",
            SYNC_UNITY_DISCOVERY_MODE="staged",
            UNITY_STAGING_CONCURRENT_CATALOGS="true",
            UNITY_STAGING_COMPARISON_MODE="verify",
            UNITY_STAGING_APPLICATION_MODE="bulk",
        )
        try:
            for args, cwd, name, extra in [
                (
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.main:app",
                        "--reload",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(api_port),
                    ],
                    repo / "server",
                    "api",
                    {},
                ),
                (
                    [
                        "npm",
                        "run",
                        "dev",
                        "--",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(vite_port),
                    ],
                    repo / "client",
                    "vite",
                    {"MARKETPLACE_API_TARGET": f"http://127.0.0.1:{api_port}"},
                ),
            ]:
                log = (output / (name + ".log")).open("w")
                log_files.append(log)
                services.append(
                    subprocess.Popen(
                        args,
                        cwd=cwd,
                        env={**env, **extra},
                        stdout=log,
                        stderr=log,
                        start_new_session=True,
                    )
                )
            ready(f"http://127.0.0.1:{api_port}/openapi.json", services[0])
            ready(f"http://127.0.0.1:{vite_port}", services[1])
            for scenario in ("cancel", "partial", "completion", "cancel-mobile"):
                if scenario == "partial":

                    def respond(handler):
                        if (
                            "/schemas?" in handler.path
                            and "catalog_name=secondary" in handler.path
                        ):
                            handler.send_error(403)
                            return True
                        return False

                    cast(dict[str, object], state)["respond"] = respond
                if scenario == "completion":
                    # Fresh complete evidence follows the failed child; no earlier partial flag can certify this generation.
                    state.pop("respond", None)
                    state.pop("before_request", None)
                if scenario == "cancel-mobile":
                    cast(dict[str, object], state)["before_request"] = lambda path: (
                        time.sleep(0.5)
                    )
                run = enqueue_source_sync(source, db)
                db.commit()
                children = (
                    [
                        subprocess.Popen(
                            [sys.executable, "-c", COMPLETION_WORKER, str(run.id)],
                            cwd=repo / "server",
                            env=env,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE,
                        )
                    ]
                    if scenario == "completion"
                    else workers(world, run.id, 3)
                )
                if scenario == "completion":
                    assert children[0].wait(timeout=60) == 0, (
                        children[0].stderr.read().decode() if children[0].stderr else ""
                    )
                browser_env = dict(
                    env,
                    REPO=str(repo),
                    BASE=f"http://127.0.0.1:{vite_port}",
                    FIXTURE_TOKEN=create_session_token(admin.id),
                    SOURCE=str(source.id),
                    RUN=str(run.id),
                    OUT=str(output),
                    SCENARIO=scenario,
                )
                try:
                    result = subprocess.run(
                        ["node", "-e", BROWSER],
                        env=browser_env,
                        cwd=repo,
                        capture_output=True,
                        text=True,
                        timeout=75,
                    )
                    assert result.returncode == 0, result.stderr
                    for child in children:
                        assert child.wait(timeout=15) == 0
                    if scenario == "completion":
                        # Resume the same checkpoint with ordinary workers and prove counters are not applied twice.
                        db.expire_all()
                        from app.source_systems.model import SourceSystemSyncRun
                        from app.unity_catalog.sync.staging_model import StagedDiscovery

                        paused = db.get_one(SourceSystemSyncRun, run.id)
                        counters = (
                            paused.assets_discovered,
                            paused.assets_created,
                            paused.assets_updated,
                        )
                        db.rollback()
                        recovery = workers(world, run.id, 1)
                        try:
                            assert recovery[0].wait(timeout=45) == 0
                        finally:
                            for worker in recovery:
                                if worker.poll() is None:
                                    worker.kill()
                                worker.wait()
                        db.expire_all()
                        completed = db.get_one(SourceSystemSyncRun, run.id)
                        assert completed.status == "succeeded", completed.error_code
                        assert counters == (
                            completed.assets_discovered,
                            completed.assets_created,
                            completed.assets_updated,
                        )
                        assert db.get_one(StagedDiscovery, run.id).finalization[
                            "required_complete"
                        ]
                finally:
                    for child in children:
                        if child.poll() is None:
                            child.kill()
                        child.wait()
        finally:
            for process in services:
                os.killpg(process.pid, signal.SIGTERM)
            for process in services:
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            for log in log_files:
                log.close()
