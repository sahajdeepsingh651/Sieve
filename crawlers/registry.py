from typing import Optional
from models import CompanyConfig
from crawlers.base import BaseCrawler
from crawlers.greenhouse import GreenhouseCrawler
from crawlers.workday import WorkdayCrawler
from crawlers.smartrecruiters import SmartRecruitersCrawler
from crawlers.lever import LeverCrawler
from crawlers.amazon import AmazonCrawler
from crawlers.atlassian import AtlassianCrawler
from crawlers.linkedin import LinkedInGuestCrawler
from crawlers.web_crawler import WebScraperCrawler

CRAWLER_MAP = {
    "greenhouse": GreenhouseCrawler,
    "workday": WorkdayCrawler,
    "smartrecruiters": SmartRecruitersCrawler,
    "lever": LeverCrawler,
    "amazon": AmazonCrawler,
    "atlassian": AtlassianCrawler,
    "linkedin": LinkedInGuestCrawler,
    "web_crawler": WebScraperCrawler
}

def get_crawler(config: CompanyConfig) -> Optional[BaseCrawler]:
    crawler_cls = CRAWLER_MAP.get(config.crawler_type)
    if not crawler_cls:
        return None
    return crawler_cls(config)
