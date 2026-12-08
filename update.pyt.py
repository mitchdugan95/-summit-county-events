import json, os, re, hashlib, datetime as dt, urllib.request, urllib.parse, urllib.robotparser, time, html
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
from pathlib import Path
TZ=ZoneInfo('America/Denver'); TODAY=dt.datetime.now(TZ).date(); NOW=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
ROOT=Path(__file__).parent; UA='SummitCalendar/1.0 (public event calendar)'
class Parser(HTMLParser):
 def __init__(self): super().__init__(); self.active=False; self.buf=[]; self.data=[]
 def handle_starttag(self,t,a):
  if t=='script' and dict(a).get('type','').lower()=='application/ld+json': self.active=True; self.buf=[]
 def handle_data(self,d):
  if self.active:self.buf.append(d)
 def handle_endtag(self,t):
  if t=='script' and self.active:
   self.active=False
   try:self.data.append(json.loads(''.join(self.buf)))
   except ValueError:pass

def get(url):
 with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':UA}),timeout=25) as r:return r.read(8_000_000).decode('utf-8','replace')
def walk(x):
 if isinstance(x,list):
  for y in x:yield from walk(y)
 elif isinstance(x,dict):
  typ=x.get('@type',[]); typ=[typ] if isinstance(typ,str) else typ
  if any(str(t).endswith('Event') for t in typ):yield x
  for y in x.values():yield from walk(y)
def clean(s):return re.sub(r'\s+',' ',html.unescape(re.sub('<[^>]+>','',str(s or '')))).strip()
def date(s):return dt.date.fromisoformat(s[:10])
def normalize(x,source):
 name=clean(x.get('name')); start=x.get('startDate'); end=x.get('endDate'); url=x.get('url') or x.get('@id') or source
 if not name or not isinstance(start,str):return None
 try:
  if date(start)<TODAY or date(start)>TODAY+dt.timedelta(days=365):return None
  stamp(start)
  if end:stamp(end)
 except (ValueError,TypeError):return None
 loc=x.get('location') or {}; loc=loc[0] if isinstance(loc,list) and loc else loc
 if isinstance(loc,dict):
  addr=loc.get('address') or {}; loc=clean(loc.get('name'))+(', '+clean(addr.get('addressLocality')) if isinstance(addr,dict) and addr.get('addressLocality') else '')
 url=urllib.parse.urljoin(source,str(url)); status=str(x.get('eventStatus',''))
 return dict(name=name,start=start,end=end,location=clean(loc),url=url,source=source,status=status)
def stamp(s):
 if len(s)==10:return ';VALUE=DATE:'+s.replace('-','')
 d=dt.datetime.fromisoformat(s.replace('Z','+00:00')); d=d.replace(tzinfo=TZ) if d.tzinfo is None else d
 return ':'+d.astimezone(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
def esc(s):return str(s or '').replace('\\','\\\\').replace('\n','\\n').replace('\r','').replace(';','\\;').replace(',','\\,')
def fold(s):
 out=[]; line=''
 for c in s:
  if len((line+c).encode())>75:out.append(line);line=' '
  line+=c
 return '\r\n'.join(out+[line])
def key(e):return hashlib.sha256((e['name'].casefold()+'|'+e['start'][:10]+'|'+e['location'].casefold()).encode()).hexdigest()[:32]
def collect(source):
 u=urllib.parse.urlsplit(source); rp=urllib.robotparser.RobotFileParser(); robots=u.scheme+'://'+u.netloc+'/robots.txt'
 try:rp.parse(get(robots).splitlines())
 except Exception as exc:raise RuntimeError('robots policy unavailable') from exc
 if not rp.can_fetch(UA,source):raise RuntimeError('robots policy disallows collection')
 p=Parser();p.feed(get(source)); return [e for x in walk(p.data) if (e:=normalize(x,source))]
def main():
 config=json.loads((ROOT/'sources.json').read_text()); cachefile=ROOT/'cache.json'; cache=json.loads(cachefile.read_text()) if cachefile.exists() else {}; successes=0
 for source in config['websites']:
  try:
   events=collect(source)
   if not events:raise RuntimeError('no upcoming structured events found; retaining prior data')
   cache[source]=events;successes+=1;print(source,len(events))
  except Exception as exc:print('WARNING',source,type(exc).__name__,str(exc))
  time.sleep(1)
 manual=json.loads((ROOT/'manual.json').read_text()); events={}
 for e in [e for v in cache.values() for e in v]+manual:
  if date(e['start'])<TODAY:continue
  events[key(e)]=e
 if not events:raise SystemExit('No events available; refusing empty deployment')
 if not successes:print('WARNING: no live source refreshed; using retained/manual listings')
 cachefile.write_text(json.dumps(cache,indent=2,ensure_ascii=False)+'\n'); out=ROOT/'site';out.mkdir(exist_ok=True)
 lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Summit County Events//EN','CALSCALE:GREGORIAN','X-WR-CALNAME:🏔️ Summit County Events','X-WR-TIMEZONE:America/Denver']
 for k,e in sorted(events.items(),key=lambda p:p[1]['start']):
  if 'Cancelled' in e.get('status','') or 'Postponed' in e.get('status',''):continue
  lines+=['BEGIN:VEVENT','UID:'+k+'@summit-calendar','DTSTAMP:'+NOW,'DTSTART'+stamp(e['start'])]
  if e.get('end') and stamp(e['end'])>stamp(e['start']):lines+=['DTEND'+stamp(e['end'])]
  lines+=['SUMMARY:'+esc(e['name']),'LOCATION:'+esc(e['location']),'DESCRIPTION:'+esc('Confirm details with organizer: '+e['url']),'URL:'+e['url'],'END:VEVENT']
 lines+=['END:VCALENDAR'];(out/'calendar.ics').write_bytes(('\r\n'.join(map(fold,lines))+'\r\n').encode());(out/'index.html').write_text('<meta charset="utf-8"><h1>Summit County Events</h1><a href="calendar.ics">Calendar feed</a>');print('Listings:',len(events))
if __name__=='__main__':main()
