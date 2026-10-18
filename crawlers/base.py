import logging
import requests
from abc import ABC, abstractmethod
from typing import List, Optional
from models import Job, CompanyConfig

logger = logging.getLogger(__name__)

class BaseCrawler(ABC):
    def __init__(self, config: CompanyConfig):
        self.config = config
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "application/json, text/html, */*",
            "Accept-Language": "en-US,en;q=0.9"
        })
        self.timeout = 15

    @abstractmethod
    def crawl(self) -> List[Job]:
        """Fetch and return a list of standard Job objects."""
        pass

    def clean_text(self, text: Optional[str]) -> str:
        if not text:
            return ""
        return " ".join(text.split())
