"""Download the offline ZIP/city location data:  python -m job_finder_agent.setup_geo"""
from .geo import download_gazetteer

if __name__ == "__main__":
    download_gazetteer()
