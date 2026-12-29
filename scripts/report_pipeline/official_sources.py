"""Curated public issuer identities and topic-bound discovery leads.
No domain, catalogue entry, or search hit alone proves a document's publisher,
relevance, factual claims, or case eligibility. Expand with reviewed official URLs.
"""
from urllib.parse import urlsplit

# Exact hosts only. Native canonical names plus observed official brand aliases.
IDENTITIES = {
    "www.epa.gov": ("U.S. Environmental Protection Agency", ("US EPA", "U.S. EPA", "United States Environmental Protection Agency", "Environmental Protection Agency", "EPA")),
    "epa.gov": ("U.S. Environmental Protection Agency", ("US EPA", "U.S. EPA", "United States Environmental Protection Agency", "Environmental Protection Agency", "EPA")),
    "www.fws.gov": ("U.S. Fish & Wildlife Service", ("U.S. Fish and Wildlife Service", "United States Fish and Wildlife Service", "US Fish & Wildlife Service", "U.S. Fish & Wildlife Service")),
    "www.usgs.gov": ("U.S. Geological Survey", ("USGS", "U.S. Geological Survey", "United States Geological Survey")),
    "water.usgs.gov": ("U.S. Geological Survey", ("USGS", "U.S. Geological Survey", "United States Geological Survey")),
    "www.nie.re.kr": ("국립생태원", ("국립생태원", "National Institute of Ecology")),
    "www.suncheon.go.kr": ("순천시", ("순천시", "순천시청", "순천", "Suncheon City")),
    "www.sfwmd.gov": ("South Florida Water Management District", ("South Florida Water Management District", "SFWMD")),
    "www.ramsar.org": ("Convention on Wetlands", ("Convention on Wetlands", "The Convention on Wetlands", "Ramsar Convention")),
    "www.coast.noaa.gov": ("NOAA Office for Coastal Management", ("NOAA Office for Coastal Management", "Office for Coastal Management", "NOAA")),
    "coast.noaa.gov": ("NOAA Office for Coastal Management", ("NOAA Office for Coastal Management", "Office for Coastal Management", "NOAA")),
    "response.restoration.noaa.gov": ("NOAA Office of Response and Restoration", ("Office of Response and Restoration", "NOAA Office of Response and Restoration", "NOAA")),
}
# Reviewed wetland pilot catalogue. The rows are leads, not cached qualification.
# Named cases first; multiple distinct institutions; Korean and English originals.
WETLAND_LEADS = (
    ("https://www.suncheon.go.kr/kr/news/0006/0001/?mode=view&seq=67415", "순천시 습지 복원 기록", "순천시 습지 복원"),
    ("https://www.sfwmd.gov/our-work/kissimmee-river", "Kissimmee River", "Kissimmee River restoration"),
    ("https://www.fws.gov/project/marsh-restoration-prime-hook-national-wildlife-refuge", "Marsh Restoration at Prime Hook National Wildlife Refuge", "Prime Hook National Wildlife Refuge marsh restoration"),
    ("https://www.coast.noaa.gov/states/stories/southbridge-wetlands.html", "New Wetland Park in Delaware Solves Decades of Flooding Issues", "Southbridge Wetlands Park"),
    ("https://www.nie.re.kr/nie/main/contents.do?menuNo=200160", "습지의 가치", ""),
    ("https://www.epa.gov/wetlands/why-are-wetlands-important", "Why are Wetlands Important?", ""),
    ("https://www.ramsar.org/about/our-mission/importance-wetlands", "The importance of wetlands", ""),
    ("https://water.usgs.gov/nwsum/WSP2425/functions.html", "Wetland Functions, Values, and Assessment", ""),
    ("https://www.nie.re.kr/nie/main/contents.do?menuNo=200248", "습지연구", ""),
    ("https://www.epa.gov/wetlands/basic-information-about-wetland-restoration-and-protection", "Basic Information about Wetland Restoration and Protection", ""),
    ("https://www.fws.gov/locations/pocosin-lakes-national-wildlife-refuge/projects-and-research", "Projects and Research of Pocosin Lakes National Wildlife Refuge", "Pocosin Lakes National Wildlife Refuge hydrology restoration"),
    ("https://response.restoration.noaa.gov/about/media/after-century-apart-noaa-and-partners-reunite-former-wetland-san-francisco-bays-tides.ht", "After a Century Apart, NOAA and Partners Reunite a Former Wetland with San Francisco Bay's Tides", "Cullinan Ranch wetland restoration"),
)
def identity_for_url(url):
    try:
        p=urlsplit(url)
        return IDENTITIES.get(p.hostname or "") if p.scheme=="https" and not p.username and not p.password and p.port in (None,443) else None
    except (ValueError,TypeError):
        return None

def official_candidates(topic,category,*,case_missing=False):
    if category!="자연·환경·지리" or not any(x in topic.casefold() for x in ("습지","wetland","peatland","marsh restoration")):
        return []
    return [{"url":url,"title":title,"case_hint":hint,"discovery":"reviewed_official_catalogue"} for url,title,hint in WETLAND_LEADS]

def facet_queries(topic,category):
    return (["wetland ecosystem function restoration field study", "습지 생태계 기능 복원 사례"]
            if official_candidates(topic,category) else [])
