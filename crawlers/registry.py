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
from crawlers.google import GoogleCrawler
from crawlers.eightfold import EightfoldCrawler
from crawlers.oracle_hcm import OracleHCMCrawler
from crawlers.ibm import IBMCrawler
from crawlers.ashby import AshbyCrawler
from crawlers.yc import YCCrawler
from crawlers.wellfound import WellfoundCrawler
from crawlers.infosys import InfosysCrawler
from crawlers.hashedin import HashedInCrawler
from crawlers.vehant import VehantCrawler
from crawlers.avature import AvatureCrawler
from crawlers.workable import WorkableCrawler
from crawlers.keka import KekaCrawler
from crawlers.zoho import ZohoRecruitCrawler
from crawlers.icims import ICIMSCrawler
from crawlers.jibe import JibeCrawler

CRAWLER_MAP = {
    "greenhouse": GreenhouseCrawler,
    "workday": WorkdayCrawler,
    "smartrecruiters": SmartRecruitersCrawler,
    "lever": LeverCrawler,
    "amazon": AmazonCrawler,
    "atlassian": AtlassianCrawler,
    "linkedin": LinkedInGuestCrawler,
    "google": GoogleCrawler,
    "eightfold": EightfoldCrawler,
    "oracle_hcm": OracleHCMCrawler,
    "ibm": IBMCrawler,
    "ashby": AshbyCrawler,
    "yc": YCCrawler,
    "wellfound": WellfoundCrawler,
    "infosys": InfosysCrawler,
    "hashedin": HashedInCrawler,
    "vehant": VehantCrawler,
    "avature": AvatureCrawler,
    "workable": WorkableCrawler,
    "keka": KekaCrawler,
    "zoho": ZohoRecruitCrawler,
    "icims": ICIMSCrawler,
    "jibe": JibeCrawler,
}

def get_crawler(config: CompanyConfig) -> Optional[BaseCrawler]:
    crawler_cls = CRAWLER_MAP.get(config.crawler_type)
    if not crawler_cls:
        return None
    return crawler_cls(config)
