import json, os, re, hashlib, datetime as dt, urllib.request, urllib.parse, urllib.robotparser, time, html
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET
from urllib.error import HTTPError, URLError
from collections import defaultdict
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
 for attempt in range(3):
  try:
   with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':UA}),timeout=8) as r:return r.read(8_000_000).decode('utf-8','replace')
  except HTTPError:raise
  except (URLError, TimeoutError):
   if attempt==2:raise
   time.sleep(2**attempt)
def walk(x):
 if isinstance(x,list):
  for y in x:yield from walk(y)
 elif isinstance(x,dict):
  typ=x.get('@type',[]); typ=[typ] if isinstance(typ,str) else typ
  if any(str(t).endswith('Event') for t in typ):yield x
  for y in x.values():yield from walk(y)
def clean(s):return re.sub(r'\s+',' ',html.unescape(re.sub('<[^>]+>','',str(s or '')))).strip()
def date(s):return dt.date.fromisoformat(s[:10])
def still_current(e):
 if date(e['start'])>=TODAY:return True
 end=e.get('end')
 if not end:return False
 try:
  # All-day DTEND is exclusive; timed ends use Mountain midnight.
  if len(end)==10:return dt.date.fromisoformat(end)>TODAY
  d=dt.datetime.fromisoformat(end.replace('Z','+00:00'))
  if d.tzinfo is None:d=d.replace(tzinfo=TZ)
  return d>dt.datetime.combine(TODAY,dt.time.min,tzinfo=TZ)
 except (ValueError,TypeError):return False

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
class Links(HTMLParser):
 def __init__(self):super().__init__();self.urls=[]
 def handle_starttag(self,t,a):
  a=dict(a)
  if t in ('a','link') and a.get('href'):self.urls.append(a['href'])

class Cards(HTMLParser):
 def __init__(self):
  super().__init__(); self.stack=[]; self.cards=[]
 def handle_starttag(self,t,a):
  a=dict(a); node={'tag':t,'attrs':a,'text':[],'head':[],'dates':[],'links':[]};
  if t in ('br','img','input','meta','link','hr','source','wbr','area','base','embed','param','track','col'):return
  self.stack.append(node)
  if t=='time' and a.get('datetime'):
   for n in self.stack:n['dates'].append(a['datetime'])
  if t=='a' and a.get('href'):
   for n in self.stack:n['links'].append(a['href'])
 def handle_data(self,d):
  for n in self.stack:n['text'].append(d)
 def handle_endtag(self,t):
  ix=next((i for i in range(len(self.stack)-1,-1,-1) if self.stack[i]['tag']==t),None)
  if ix is None:return
  n=self.stack[ix];self.stack=self.stack[:ix];txt=clean(' '.join(n['text']))
  if t in ('h2','h3','h4','h5'):
   for parent in self.stack:parent['head'].append(txt)
  if t in ('article','li','div','a','section') and 8<len(txt)<700 and len(n['head'])==1:self.cards.append((txt,n))

MONTH_DATE=r'(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2}'
ADAPTERS={
 'dillonamp.com':('Dillon Amphitheater, Dillon, CO','/all-live-music'),
 'visitcoppermountain.com':('Copper Mountain, CO','/calendar'),
 'discovervail.com':('Vail, CO','/events/'),
 'townoffrisco.com':('Frisco, CO','/'),
 'dillonamphitheater.com':('Dillon Amphitheater, Dillon, CO','/'),
 'bellyupaspen.com':('Belly Up Aspen, Aspen, CO','/'),
 'arapahoebasin.com':('Arapahoe Basin, CO','/events/'),
 'coppercolorado.com':('Copper Mountain, CO','/events-activities/events-calendar/'),
}
def card_events(raw,url,location):
 p=Cards();p.feed(raw);out=[]
 for txt,n in p.cards:
  title=n['head'][0]; dates=list(dict.fromkeys(n['dates']))
  if not dates:
   dates=[]
   for m in re.findall(MONTH_DATE,txt,re.I):
    try:dates.append(dt.datetime.strptime(m.replace(',',''),'%B %d %Y').date().isoformat())
    except ValueError:pass
  dates=list(dict.fromkeys(dates))
  if not dates or len(dates)>2 or len(title)<3 or title.lower() in ('events','upcoming events','view events calendar'):continue
  links=[urllib.parse.urljoin(url,h) for h in n['links'] if not h.startswith(('#','mailto:','tel:'))]
  link=next((h for h in links if re.search(r'event|show|concert|ticket',urllib.parse.urlsplit(h).path,re.I)),url)
  e=normalize({'name':title,'startDate':dates[0],'endDate':dates[1] if len(dates)==2 else None,'location':location,'url':link},url)
  if e:out.append(e)
 return out

def collect(source):
 policies={}; errors=[]; found={}; visited=set(); queue=[source]; feeds=[]
 adapter=ADAPTERS.get(urllib.parse.urlsplit(source).netloc.removeprefix("www."))
 def fetch(url):
  u=urllib.parse.urlsplit(url); host=u.scheme+'://'+u.netloc
  if host not in policies:
   rp=urllib.robotparser.RobotFileParser();rp.set_url(host+'/robots.txt');
   try:rp.parse(get(host+'/robots.txt').splitlines())
   except HTTPError as exc:
    if exc.code!=404:raise
    rp.parse([])
   policies[host]=rp
  if not policies[host].can_fetch(UA,url):raise RuntimeError('robots disallows '+url)
  time.sleep(.4);return get(url)
 def add(e):
  if e:found[key(e)]=e
 def relevant(url):
  u=urllib.parse.urlsplit(url); path=u.path.lower().rstrip('/')
  return bool(re.search(r'/(events?|shows?|concerts?|calendar|festivals?|tickets?|live-music|all-live-music|events-activities|entertainment|event-calendar|upcoming-events)(/|$)',path)) and not re.search(r'/(category|tag|page|archive)/',path)
 def feed(raw,url):
  for block in re.findall(r'BEGIN:VEVENT\r?\n(.*?)END:VEVENT',re.sub(r'\r?\n[ \t]','',raw),re.S):
   fields={}
   for line in block.splitlines():
    if ':' in line:
     k,v=line.split(':',1);fields[k.split(';')[0]]=(k,v)
   def val(k):return fields.get(k,('',''))[1].replace('\\,',',').replace('\\;',';').replace('\\n',' ')
   def convert(k):
    spec,v=fields.get(k,('',''))
    if not v:return None
    if len(v)==8:return dt.datetime.strptime(v,'%Y%m%d').date().isoformat()
    d=dt.datetime.strptime(v.rstrip('Z'),'%Y%m%dT%H%M%S'); zone=re.search(r'TZID=([^;:]+)',spec)
    return d.replace(tzinfo=dt.timezone.utc if v.endswith('Z') else ZoneInfo(zone.group(1)) if zone else TZ).isoformat()
   if 'RRULE' in fields:continue
   try:
    start=convert('DTSTART');end=convert('DTEND')
    if start and date(start)>=TODAY and date(start)<=TODAY+dt.timedelta(days=365):add(dict(name=val('SUMMARY'),start=start,end=end,location=val('LOCATION'),url=val('URL') or url,source=source,status='EventCancelled' if val('STATUS')=='CANCELLED' else ''))
   except (ValueError,KeyError):continue
 try:
  raw=fetch(source);queue=[]
 except Exception as exc:raise RuntimeError(str(exc))
 origin=urllib.parse.urlsplit(source).netloc.removeprefix('www.')
 def inspect(url,raw,discover):
  if 'BEGIN:VCALENDAR' in raw[:300]:feed(raw,url);return
  p=Parser();p.feed(raw)
  for x in walk(p.data):add(normalize(x,url))
  if adapter:
   for e in card_events(raw,url,adapter[0]):add(e)
  if not discover:return
  l=Links();l.feed(raw)
  for href in l.urls:
   u=urllib.parse.urljoin(url,href).split('#')[0]; parts=urllib.parse.urlsplit(u)
   if parts.scheme!='https':continue
   if parts.path.endswith('.ics') or 'ical=' in parts.query:feeds.append(u)
   elif parts.netloc.removeprefix('www.')==origin and relevant(u) and u not in queue:queue.append(u)
 inspect(source,raw,True);visited.add(source)
 if adapter:
  target=urllib.parse.urljoin(source,adapter[1]);
  if target!=source:queue.insert(0,target)
 # The Events Calendar public REST API, only on sites advertising WordPress.
 if 'tribe-events' in raw or 'tribe/events/v1' in raw:
  base=urllib.parse.urljoin(source,'/wp-json/tribe/events/v1/events')
  for page in range(1,4):
   try:
    api=base+'?'+urllib.parse.urlencode({'start_date':TODAY.isoformat(),'per_page':50,'page':page})
    data=json.loads(fetch(api)); items=data.get('events',[])
    for x in items:
     venue=x.get('venue') or {}; venue=venue if isinstance(venue,dict) else {}
     add(normalize({'name':x.get('title'),'startDate':x.get('start_date'),'endDate':x.get('end_date'),'url':x.get('url'),'location':{'name':venue.get('venue'),'address':{'addressLocality':venue.get('city')}}},source))
    if not items or page>=data.get('total_pages',1):break
   except Exception as exc:errors.append('WP API: '+str(exc));break
 # Discover event detail URLs from declared sitemaps, with strict bounds.
 maps=list(next(iter(policies.values())).site_maps() or [])[:2]
 for m in maps:
  try:
   root=ET.fromstring(fetch(m)); locs=[x.text for x in root.iter() if x.tag.split('}')[-1]=='loc' and x.text]
   if root.tag.endswith('sitemapindex'):
    for sub in [x for x in locs if re.search('event|show|post',x,re.I)][:2]:
     tree=ET.fromstring(fetch(sub));queue.extend(x.text for x in tree.iter() if x.tag.split('}')[-1]=='loc' and x.text and relevant(x.text))
   else:queue.extend(x for x in locs if relevant(x))
  except Exception as exc:errors.append(str(exc))
 for url in list(dict.fromkeys(feeds))[:3]:
  try:feed(fetch(url),url)
  except Exception as exc:errors.append(str(exc))
 for url in queue:
  if len(visited)>=30 or len(errors)>=15:break
  if url in visited or urllib.parse.urlsplit(url).netloc.removeprefix('www.')!=origin:continue
  try:inspect(url,fetch(url),True);visited.add(url)
  except Exception as exc:errors.append(str(exc))
 print('SOURCE',source,'pages',len(visited),'events',len(found),'errors',len(errors),errors[:2],flush=True)
 return list(found.values()), {"pages":len(visited),"errors":errors[:15]}
# V5: authorized provider feeds and artist watchlist.
CITIES={'vail','avon','beaver creek','edwards','minturn','dillon','silverthorne','frisco','breckenridge','keystone','copper mountain','copper','leadville','steamboat springs','aspen','snowmass village','snowmass','ar apahoe basin','arapahoe basin','montezuma'}
ARTISTS=['ILLENIUM','Louis the Child','GRiZ','Big Gigantic','Subtronics','CloZee','Odesza','Zeds Dead','John Summit','Dom Dolla','FISHER','Diplo','Marshmello','ZHU','Disco Lines','Pretty Lights','Tape B','LSDREAM','Of The Trees','Big Wild']
NEW_SOURCES=['https://www.dillonamp.com/all-live-music','https://www.coppercolorado.com/events-activities/events-calendar/','https://www.visitcoppermountain.com/calendar']
def regional(city,region,country):
 return clean(city).casefold() in CITIES and clean(region).casefold() in {'co','colorado'} and clean(country).casefold() in {'us','usa','united states','united states of america'}
def bandsintown(artist):
 token=os.environ.get('BANDSINTOWN_APP_ID')
 if not token:return [],{'pages':0,'errors':[],'status':'disabled: requires approved multi-artist access'}
 url='https://rest.bandsintown.com/artists/'+urllib.parse.quote(artist,safe='')+'/events?'+urllib.parse.urlencode({'app_id':token,'date':'upcoming'})
 data=json.loads(get(url));out=[]
 for x in data:
  v=x.get('venue') or {}
  if not regional(v.get('city'),v.get('region'),v.get('country')):continue
  e=normalize({'name':x.get('title') or artist,'startDate':x.get('datetime'),'url':x.get('url'),'location':{'name':v.get('name'),'address':{'addressLocality':v.get('city')}}},'https://www.bandsintown.com/')
  if e:out.append(e)
 return out,{'pages':1,'errors':[],'status':'ok'}
def authorized_feed(label,env):
 # Contract: an authorized HTTPS JSON feed of schema.org Event objects.
 url=os.environ.get(env)
 if not url:return [],{'pages':0,'errors':[],'status':'disabled: authorized feed URL not configured'}
 if urllib.parse.urlsplit(url).scheme!='https':raise ValueError('HTTPS feed required')
 data=json.loads(get(url));out=[]
 for x in walk(data):
  loc=x.get('location') or {};addr=loc.get('address') or {} if isinstance(loc,dict) else {}
  if not isinstance(addr,dict):continue
  country=addr.get('addressCountry');country=country.get('name') if isinstance(country,dict) else country
  if not regional(addr.get('addressLocality'),addr.get('addressRegion'),country):continue
  e=normalize(x,'https://'+label)
  if e:out.append(e)
 return out,{'pages':1,'errors':[],'status':'ok'}
def main():
 config=json.loads((ROOT/'sources.json').read_text()); cachefile=ROOT/'cache.json'; cache=json.loads(cachefile.read_text()) if cachefile.exists() else {}; successes=0; report={}
 def run(source):
  try:
   items,details=collect(source);return source,items,details
  except Exception as exc:print('WARNING',source,str(exc),flush=True);return source,[],{"pages":0,"errors":[str(exc)]}
 websites=[x for x in config['websites'] if urllib.parse.urlsplit(x).netloc.removeprefix('www.') not in {'dillonamphitheater.com','coppercolorado.com'}]+NEW_SOURCES
 # Keep geographic discovery independent of the artist watchlist.
 def job(source):
  if source.startswith('artist:'):
   try:items,details=bandsintown(source[7:]);return source,items,details
   except Exception as exc:return source,[],{'pages':0,'errors':[type(exc).__name__],'status':'failed'}
  if source in provider_env:
   try:items,details=authorized_feed(source,provider_env[source]);return source,items,details
   except Exception as exc:return source,[],{'pages':0,'errors':[type(exc).__name__],'status':'failed'}
  return run(source)
 provider_env={'axs.com':'AXS_EVENT_FEED_URL','tixr.com':'TIXR_EVENT_FEED_URL','artist-feeds':'ARTIST_EVENT_FEED_URL'}
 print('Collector V5',flush=True)
 with ThreadPoolExecutor(max_workers=5) as pool:
  for source,items,details in pool.map(job,list(dict.fromkeys(websites))+list(provider_env)+['artist:'+a for a in ARTISTS]):
   report[source]={'collected_this_run':len(items),'previously_cached':len(cache.get(source,[])),**details}
   if items:
    old={key(e):e for e in cache.get(source,[]) if still_current(e)};old.update({key(e):e for e in items});cache[source]=list(old.values());successes+=1
 manual=json.loads((ROOT/'manual.json').read_text()); events={}
 for e in manual+[e for v in cache.values() for e in v]:
  # The organizer includes February 2; all-day DTEND is exclusive.
  if (e['name']=='International Snow Sculpture Championships'
      and e['start']=='2027-01-23' and e.get('end')=='2027-02-02'
      and (e.get('url') or '').rstrip('/')=='https://gobreck.com/event/international-snow-sculpture-championships'):
   e=dict(e,end='2027-02-03')
  if not still_current(e):continue
  # Prefer the verified manual festival dates over this specific duplicate.
  if (e['name'].strip().casefold()=='breckenridge ullr fest'
      and e['start'][:10]=='2026-12-17'
      and (e.get('url') or '').rstrip('/')=='https://gobreck.com/event/ullr-fest'):continue
  # Frisco's Copper event cards can return their "When" label as an event title.
  if e['name'].strip().casefold()=='when':
   link=urllib.parse.urlsplit(e.get('url') or '')
   if link.netloc.lower().removeprefix('www.')=='townoffrisco.com' and link.path.startswith('/event/copper-mountain-events/'):continue
  events[key(e)]=e
 if not events:raise SystemExit('No events available; refusing empty deployment')
 if not successes:print('WARNING: no live source refreshed; using retained/manual listings')
 cachefile.write_text(json.dumps(cache,indent=2,ensure_ascii=False)+'\n'); out=ROOT/'site';out.mkdir(exist_ok=True)
 (out/'coverage.json').write_text(json.dumps(report,indent=2)+'\n')
 lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Summit County Events//EN','CALSCALE:GREGORIAN','X-WR-CALNAME:🏔️ Summit County Events','X-WR-TIMEZONE:America/Denver']
 for k,e in sorted(events.items(),key=lambda p:p[1]['start']):
  if 'Cancelled' in e.get('status','') or 'Postponed' in e.get('status',''):continue
  lines+=['BEGIN:VEVENT','UID:'+k+'@summit-calendar','DTSTAMP:'+NOW,'DTSTART'+stamp(e['start'])]
  if e.get('end') and stamp(e['end'])>stamp(e['start']):lines+=['DTEND'+stamp(e['end'])]
  lines+=['SUMMARY:'+esc(e['name']),'LOCATION:'+esc(e['location']),'DESCRIPTION:'+esc('Confirm details with organizer: '+e['url']),'URL:'+e['url'],'END:VEVENT']
 lines+=['END:VCALENDAR'];(out/'calendar.ics').write_bytes(('\r\n'.join(map(fold,lines))+'\r\n').encode());(out/'index.html').write_text('<meta charset="utf-8"><h1>Summit County Events</h1><a href="calendar.ics">Calendar feed</a>');print('Listings:',len(events))
if __name__=='__main__':main()
