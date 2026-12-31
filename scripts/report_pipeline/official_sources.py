"""Curated public issuer identities and topic-bound discovery leads.
No domain, catalogue entry, or search hit alone proves a document's publisher,
relevance, factual claims, or case eligibility. Expand with reviewed official URLs.
"""
from urllib.parse import urlsplit

# Exact hosts only. Native canonical names plus observed official brand aliases.
IDENTITIES = {
    "www.nl.go.kr": ("국립중앙도서관", ("국립중앙도서관", "National Library of Korea")),
    "nl.go.kr": ("국립중앙도서관", ("국립중앙도서관", "National Library of Korea")),
    "www.loc.gov": ("Library of Congress", ("Library of Congress", "U.S. Library of Congress")),
    "blogs.loc.gov": ("Library of Congress", ("Library of Congress", "U.S. Library of Congress")),
    "www.seouledc.or.kr": ("서울에너지드림센터", ("서울에너지드림센터", "Seoul Energy Dream Center")),
    "seouledc.or.kr": ("서울에너지드림센터", ("서울에너지드림센터", "Seoul Energy Dream Center")),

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

# Institution/record-type search guidance for ALL rotation categories. These
# are bounded discovery hints, not a trusted-domain source or case list.
# Hosts are searched by the hosted tool; no inferred article URL is generated.
CATEGORY_GUIDES={
  "인문·철학":{"ko":(["nl.go.kr","aks.ac.kr"],"원전 사료 저술 논쟁 실제 사례"),"en":(["plato.stanford.edu","loc.gov"],"primary texts archives documented intellectual episode")},
  "사회·정치·법":{"ko":(["law.go.kr","kosis.kr"],"판결 법령 시행 공식 통계 정책 사례"),"en":(["oecd.org","un.org"],"official legislation court records policy implementation statistics")},
  "경제·경영":{"ko":(["bok.or.kr","kosis.kr"],"경제 지표 공식 통계 기업 사례"),"en":(["worldbank.org","oecd.org"],"official economic reports data documented enterprise or market case")},
  "과학·수학":{"ko":(["kias.re.kr","kriss.re.kr"],"연구기관 실험 관측 원문 발견 사례"),"en":(["nist.gov","nasa.gov"],"original research observation experiment or technical record")},
  "기술·공학":{"ko":(["kisti.re.kr","kist.re.kr"],"연구 개발 기술 실증 공정 장비 운영 기록"),"en":(["nist.gov","energy.gov"],"engineering technical report deployed project operational record")},
  "생명·건강":{"ko":(["kdca.go.kr","nih.go.kr"],"공식 보건 조사 연구 질병 관리"),"en":(["who.int","nih.gov"],"official health study surveillance actual clinical or public health record")},
  "자연·환경·지리":{"ko":(["nie.re.kr","me.go.kr"],"환경 조사 생태 지역 실제 보전 사업"),"en":(["epa.gov","unep.org"],"official environmental field records conservation implementation")},
  "역사·문화":{"ko":(["history.go.kr","museum.go.kr"],"사료 소장품 기록 역사 사건 공식 전시"),"en":(["loc.gov","archives.gov"],"archives primary records collection artifact historical event")},
  "예술·디자인":{"ko":(["mmca.go.kr","seouledc.or.kr"],"작품 전시 실제 건축 설계 운영 기록"),"en":(["metmuseum.org","loc.gov"],"museum collection exhibit built design primary record")},
  "언어·미디어·지식":{"ko":(["nl.go.kr","korean.go.kr"],"도서관 기록 아카이브 언어 정책 실제 사례"),"en":(["loc.gov","unesco.org"],"library archive original collection media language records")},
}

WEB_ARCHIVE_LEADS=(
    ("https://www.nl.go.kr/oasis/contents/O6020000.do","오아시스 개요","국립중앙도서관 웹자원 아카이브 OASIS"),
    ("https://blogs.loc.gov/thesignal/2020/04/happy-birthday-to-lcwa-celebrating-the-20th-anniversary-of-web-archiving-at-the-library-of-congress/","Library of Congress Web Archiving 20th anniversary","Library of Congress Web Archive"),
    ("https://www.loc.gov/programs/web-archiving/","Web Archiving Program","Library of Congress Web Archive"),
    ("https://www.nl.go.kr/oasis/contents/O6040000.do","오아시스 수집 정책",""),
    ("https://www.loc.gov/programs/web-archiving/for-researchers/","Web Archiving for Researchers",""),
    ("https://www.nl.go.kr/NL/contents/N11200000000.do","국립중앙도서관 오아시스","국립중앙도서관 웹자원 아카이브 OASIS"),
)
ARCHITECTURE_LEADS=(
    ("https://www.seouledc.or.kr/ko/page/introduce","드림센터 소개","서울에너지드림센터"),
    ("https://www.ise.fraunhofer.de/en/research-projects/seoul-energy-dream-center.html","Seoul Energy Dream Center","Seoul Energy Dream Center"),
    ("https://bullittcenter.org/2023/04/20/net-positive-energy-over-first-decade/","Net Positive Energy Over First Decade","Bullitt Center"),
    ("https://www.energy.gov/cmei/buildings/zero-energy-building-project-profiles-offices","Zero Energy Building Project Profiles: Offices",""),
)


def official_guidance(category,language):
    guide=CATEGORY_GUIDES.get(category,{}).get(language)
    if not guide:return {"domains":[],"record_types":"official original case records"}
    hosts,facet=guide
    return {"domains":list(hosts),"record_types":facet}


def official_candidates(topic,category,*,case_missing=False):
    folded=topic.casefold()
    # Independently reviewed specific URLs only; general categories use
    # domain-scoped discovery guidance rather than fabricated article paths.
    if category=="자연·환경·지리" and any(x in folded for x in ("습지","wetland","peatland","marsh restoration")):leads=WETLAND_LEADS
    elif category=="언어·미디어·지식" and any(x in folded for x in ("웹 아카이빙","웹아카이빙","웹자원 아카이브","web archiving","web archive")):leads=WEB_ARCHIVE_LEADS
    elif category=="예술·디자인" and any(x in folded for x in ("친환경 건축","지속가능한 공간","건축과 환경","sustainable architecture","zero energy building")):leads=ARCHITECTURE_LEADS
    else:leads=()
    return [{"url":url,"title":title,"case_hint":hint,"discovery":"reviewed_official_catalogue"} for url,title,hint in leads]


def facet_queries(topic,category):
    folded=topic.casefold()
    if category=="자연·환경·지리" and any(x in folded for x in ("습지","wetland","peatland","marsh restoration")):
        return ["wetland ecosystem function restoration field study", "습지 생태계 기능 복원 사례"]
    if category=="언어·미디어·지식" and any(x in folded for x in ("웹 아카이빙","웹아카이빙","웹자원 아카이브","web archiving","web archive")):
        return ["web archiving national library digital preservation", "웹 아카이빙 국가도서관 디지털 보존"]
    return []
