"""Source connectors. Each returns a list of normalized job dicts.

Verified Dec 10, 2026 against the current docs:
- USAJOBS: GET https://data.usajobs.gov/api/search (developer.usajobs.gov).
  Headers: Host, User-Agent = registered email, Authorization-Key.
- CareerOneStop Jobs V2: /v2/jobsearch/{userId}/{keyword}/{location}/{radius}/
  {sortColumns}/{sortOrder}/{startRecord}/{pageSize}/{days} (api.careeronestop.org).
  NOTE: v1 only works for enrollments before Aug 27, 2024. New keys get V2,
  so this connector uses v2. V2 response fields are the same job object as v1
  (Jobs[].JvId/JobTitle/Company/Location/Description/URL/AcquisitionDate);
  confirm on first live ingest with a real key.
- CareerOneStop State Resources: /v1/stateresources/{userId}/{state}/{audience}/
  {startRecord}/{limitRecord}. Audience value 0 is carried over from the
  original code and is UNVERIFIED (docs list the path but not the audience
  enum in the fetched text); if this endpoint errors or returns empty with a
  live key, check the audience values in the State Resources docs.
- Jobs APIs are now provided through the NLx Research Hub (Governance Board
  data request), NOT self-serve CareerOneStop signup. See BUILD-NOTES.md.
- Monster: partner token only, OFF unless MONSTER_TOKEN is set.
- Indeed: no official read API. JobSpy scraping is opt-in only and OFF
  by default (ENABLE_JOBSPY=false). Keep it off.
"""
import os, re, httpx

_STATE_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE",
    "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
    "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT",
    "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "district of columbia": "DC",
}

def _state(loc):
    """State code from a location string. USAJOBS writes full state names
    ('Valdosta, Georgia'); NLx usually writes codes ('Valdosta, GA').
    Without this, federal rows get state NULL and a state filter would hide
    them from search results."""
    if not loc:
        return None
    m = re.search(r",\s*([A-Z]{2})\b", loc)
    if m:
        return m.group(1)
    tail = loc.rsplit(",", 1)[-1].strip().lower()
    return _STATE_NAMES.get(tail)

def usajobs(keyword, location="", n=50):
    key, email = os.getenv("USAJOBS_API_KEY"), os.getenv("USAJOBS_EMAIL")
    if not key: return []
    r = httpx.get("https://data.usajobs.gov/api/search",
        params={"Keyword": keyword, "LocationName": location, "ResultsPerPage": n},
        headers={"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": key}, timeout=30)
    out = []
    for it in r.json().get("SearchResult", {}).get("SearchResultItems", []):
        d = it["MatchedObjectDescriptor"]; pay = (d.get("PositionRemuneration") or [{}])[0]
        loc = d.get("PositionLocationDisplay", "")
        out.append(dict(source="usajobs", source_id=d["PositionID"], sector="federal",
            title=d["PositionTitle"], company=d.get("OrganizationName"), location=loc, state=_state(loc),
            salary_min=pay.get("MinimumRange"), salary_max=pay.get("MaximumRange"),
            description=d.get("UserArea", {}).get("Details", {}).get("JobSummary", ""),
            url=d.get("PositionURI"), posted_at=d.get("PublicationStartDate")))
    return out

def careeronestop(keyword, location="US", n=50, days=30):
    """NLx via CareerOneStop Jobs V2: state job banks + private employers."""
    uid, tok = os.getenv("COS_USER_ID"), os.getenv("COS_TOKEN")
    if not uid: return []
    url = f"https://api.careeronestop.org/v2/jobsearch/{uid}/{keyword or '0'}/{location or 'US'}/25/0/0/0/{n}/{days}"
    r = httpx.get(url, headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    out = []
    for j in r.json().get("Jobs", []):
        loc = j.get("Location", "")
        out.append(dict(source="nlx", source_id=str(j.get("JvId")), sector="state",
            title=j.get("JobTitle"), company=j.get("Company"), location=loc, state=_state(loc),
            salary_min=None, salary_max=None, description=j.get("Description", "") or "",
            url=j.get("URL"), posted_at=j.get("AcquisitionDate")))
    return out

def monster(keyword, location="", n=50):
    tok = os.getenv("MONSTER_TOKEN")
    if not tok: return []
    r = httpx.get("https://api.jobs.com/v3/search/jobs",
        params={"title": keyword, "city": location, "country": "US", "perPage": n},
        headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"}, timeout=30)
    out = []
    for j in r.json() if isinstance(r.json(), list) else r.json().get("jobs", []):
        loc = j.get("location", "")
        out.append(dict(source="monster", source_id=str(j.get("jobid") or j.get("jobId")), sector="private",
            title=j.get("title"), company=j.get("companyname") or j.get("companyName"), location=loc,
            state=_state(loc), salary_min=None, salary_max=None, description=j.get("summary", ""),
            url=j.get("url") or j.get("jobViewUrl"), posted_at=j.get("datecreated")))
    return out

def indeed(keyword, location="", n=50):
    if os.getenv("ENABLE_JOBSPY", "false").lower() != "true": return []
    from jobspy import scrape_jobs  # MIT-licensed; opt-in
    df = scrape_jobs(site_name=["indeed"], search_term=keyword, location=location,
                     results_wanted=n, country_indeed="USA")
    out = []
    for _, j in df.iterrows():
        out.append(dict(source="indeed", source_id=str(j["id"]), sector="private", title=j["title"],
            company=j.get("company"), location=f'{j.get("location","")}', state=_state(str(j.get("location",""))),
            salary_min=j.get("min_amount"), salary_max=j.get("max_amount"),
            description=str(j.get("description") or ""), url=j["job_url"], posted_at=str(j.get("date_posted"))))
    return out

ALL = {"usajobs": usajobs, "nlx": careeronestop, "monster": monster, "indeed": indeed}
