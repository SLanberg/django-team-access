from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor, white
from reportlab.lib.utils import simpleSplit
from pypdf import PdfReader

OUT='output/pdf/team-access-design.pdf'
W,H=595.28,841.89
c=canvas.Canvas(OUT,pagesize=(W,H))
c.setTitle('Team-based access | Design and quick start')
c.setAuthor('Toro project')
NAVY=HexColor('#142B40'); TEAL=HexColor('#087E83'); INK=HexColor('#243746'); GRAY=HexColor('#536573'); PALE=HexColor('#EDF5F6'); LINE=HexColor('#DCE5EB')
def text(x,y,s,size=10,font='Helvetica',color=INK):
 c.setFillColor(color); c.setFont(font,size); c.drawString(x,y,s)
def para(x,y,s,width=507,size=10,leading=14,color=INK):
 for line in simpleSplit(s,'Helvetica',size,width):
  text(x,y,line,size,color=color); y-=leading
 return y

def heading(y,n,s):
 text(44,y,n,10,'Helvetica-Bold',TEAL); text(65,y,s,15,'Helvetica-Bold',NAVY); return y-22

def footer(n):
 c.setStrokeColor(LINE); c.line(44,37,551,37)
 text(44,23,'TORO / DJANGO BACK-OFFICE     |     DESIGN + REVIEW GUIDE',7.4,color=GRAY)
 text(525,23,f'{n} / 2',8,color=GRAY)

def box(x,y,w,h,title,lines):
 c.setFillColor(PALE); c.roundRect(x,y,w,h,7,fill=1,stroke=0)
 text(x+12,y+h-20,title,11,'Helvetica-Bold',NAVY)
 yy=y+h-37
 for line in lines: text(x+12,yy,line,9,color=GRAY); yy-=13

def arrow(x,y,x2):
 c.setStrokeColor(TEAL); c.setLineWidth(1.7); c.line(x,y,x2,y); c.line(x2-5,y+3,x2,y); c.line(x2-5,y-3,x2,y)

def code(y,lines):
 h=15*len(lines)+18
 c.setFillColor(NAVY); c.roundRect(44,y-h+8,507,h,6,fill=1,stroke=0)
 for i,line in enumerate(lines): text(56,y-7-i*15,line,9,'Courier',white)
 return y-h-5

text(44,799,'DESIGN NOTE / WORKING SLICE',9,'Helvetica-Bold',TEAL)
text(44,766,'Team-based access',27,'Helvetica-Bold',NAVY)
para(44,743,'Delegate membership decisions to leads. Keep permission design with superusers.',size=11)
y=heading(706,'01','What we built and why')
y=para(44,y,'Django 5.2 LTS + PostgreSQL + Django admin. One custom User table holds customers and staff; proxy models provide separate admin views. Each staff account has zero or one team. Existing Django Groups define the permissions.')
box(44,548,153,76,'Superuser',['Creates teams and groups','Links groups to teams','Sets or removes lead marks'])
box(221,548,153,76,'Team lead',['Adds unassigned staff','Removes ordinary members','Only within own active team'])
box(398,548,153,76,'Staff access',['Active team groups only','No personal/group grants','Superusers retain full access'])
arrow(201,586,217); arrow(378,586,394)
y=para(44,530,'Leads cannot edit team settings, move staff from another team, or change themselves, other leads, or superusers. Customers cannot join teams. An inactive team grants no rights; reactivation restores its retained grants.',size=9.6,leading=13)
y=para(44,y-7,'Why depart from Django defaults? A custom permission backend reads team groups instead of direct user grants. Authorization is reused within safe requests; membership writes reload and lock accounts, then check current access.',size=9.6,leading=13)
y=heading(y-19,'02','Start the local demo')
y=para(44,y,'On macOS, install Docker Engine and Docker Compose v2. Open Terminal in the repository root and run:',size=10)
y=code(y-3,['./start_server.command --staging'])
y=para(44,y,'The launcher creates missing secrets, builds the app, and seeds an empty staging database with 7 staff and 5,000 fictional customers. Existing data and later edits are preserved.',size=9.6,leading=13)
y-=7
box(44,y-64,245,65,'1  Open the admin',['http://localhost:4343/admin/','Superuser: admin@example.com / admin'])
box(303,y-64,248,65,'2  Try lead membership',['tyler.durden@fightclub.example','Password: staging-demo (local demo only)'])
y-=84
y=para(44,y,'Review path: sign in as superuser to inspect teams and linked groups; sign in as the lead to manage eligible members; open a customer profile and its History; inspect team transitions on a staff profile.',size=9.6,leading=13)
y=para(44,y-6,'Existing database with pending migrations? Follow the rollout on page 2. Staging setup refuses to approve existing access changes automatically. Full setup and test instructions: README.md and tests/README.md.',size=9.2,leading=12,color=GRAY)
y=para(44,y-12,'Tests: install requirements-dev.txt and Playwright Chromium; configure an isolated PostgreSQL database with a test-only CREATEDB role (see tests/README.md).',size=9.2,leading=12,color=GRAY)
y=code(y-5,['APP_ENV=production DJANGO_SECRET_KEY=test-only-secret \\', '  python manage.py test'])
footer(1); c.showPage()

text(44,799,'DESIGN NOTE / ROLLOUT + OPEN DECISIONS',9,'Helvetica-Bold',TEAL)
text(44,769,'Preserve access and evidence',24,'Helvetica-Bold',NAVY)
y=heading(735,'03','Switch real users over safely')
box(44,659,153,51,'1  Prepare',['Back up; test restoration'])
box(221,659,153,51,'2  Compare',['Review losses and increases'])
box(398,659,153,51,'3  Cut over',['Verify access before reopening'])
arrow(201,684,217); arrow(378,684,394)
y=para(44,640,'Prepare a database copy through accounts.0009 and teams.0003. Assign teams and review their groups. Keep the old permission behavior until final cutover; freeze permission and membership writes for the final check.',size=9.6,leading=13)
y=code(y-3,['python manage.py check_team_cutover'])
y=para(44,y,'The report includes inactive staff. Any permission loss blocks cutover. Review every increase; approve only the reviewed state using its approval_fingerprint as TEAM_CUTOVER_APPROVAL. Changes invalidate approval. Approval never permits losses.',size=9.6,leading=13)
y=para(44,y-5,'On the final database, repeat the frozen-state check and apply remaining migrations. Migration 0010 checks again, snapshots legacy grants, then clears direct grants. Activate the team backend; verify representative logins, lead operations, memberships, and grants before resuming service.',size=9.6,leading=13)
y=para(44,y-5,'If validation fails: stop writes and restore the consistent backup with the previous app version. A snapshot is evidence, not automatic rollback. The approval fingerprint does not lock concurrent writers.',size=9.3,leading=12,color=GRAY)
y=heading(y-20,'04','History, risks, and deliberate limits')
y=para(44,y,'Each new action record stores actor ID, email, and team name at action time. Later renames, transfers, or account deletion do not rewrite that context. Unknown legacy team/email values stay unknown; current email at import is separate evidence.',size=9.6,leading=13)
y=para(44,y-5,'Implemented audit scope: successful object detail reads, writes, membership decisions, blocks/unblocks, and exports. Lists, searches, filters, and pagination create one LIST_VIEW per request, with no object ID. Audit browsing stays silent. Authorization failures go to stderr. List metadata omits search/filter values and result IDs; it includes displayed row count. Exports support JSON/CSV.',size=9.6,leading=13)
y=para(44,y-5,'Main risks: shared team grants can broaden access; the shared account table requires strict staff/customer boundaries. Cursor pagination avoids large offsets and full customer counts, but production query/load testing is still needed. Direct model writes outside audited paths are not automatically logged. External tamper protection, retention cleanup, automated deployment, and automatic rollback are outside this slice.',size=9.6,leading=13)
y=heading(y-20,'05','Assumptions and questions for the product owner')
items=[
('Read scope','Object reads and one event per list request are logged. Is metadata sufficient without exact searches or result IDs?'),
('Membership','Assume unassigned staff and multiple leads are allowed; leads cannot remove leads. Should any of these rules differ?'),
('Reactivation','Assume enabling a team restores its grants. Is another approval required?'),
('History and retention','Who may view/export activity? How long must events remain? Propose 30 days for list events and two years for other events. Daily batched cleanup would limit volume; cleanup is not implemented.'),
('Rollout and scale','Who approves increases? What is the source database/migration state? Is historical team evidence available? What response-time and concurrency targets apply?')]
for label,body in items:
 text(44,y,label,9.3,'Helvetica-Bold',TEAL)
 y=para(155,y,body,width=396,size=9.2,leading=12)-7
footer(2); c.save()
r=PdfReader(OUT)
assert len(r.pages)==2
print(OUT)
print('Pages:',len(r.pages),'Last content baseline:',round(y,1))
