from setuptools import setup, find_packages

with open("requirements.txt") as f:
    install_requires = f.read().strip().split("\n")

# get version from __version__ variable in aidots_hospitality/__init__.py
from aidots_hospitality import __version__ as version

setup(
    name="aidots_hospitality",
    version=version,
    description="Complete Restaurant & Hotel Management System for ERPNext v15",
    author="AIDOTS / Bit2Sky India Pvt Ltd",
    author_email="info@aidots.com",
    packages=find_packages(),
    zip_safe=False,
    include_package_data=True,
    install_requires=install_requires,
)
