"""安装入口：pip install . 之后任何目录都能跑 `steward`。"""

from setuptools import find_packages, setup

setup(
    name="agent-steward",
    version="0.3.0",
    description="跨 agent 资料管家：扫描工作区与各 agent 家目录的产物，带证据裁定、隔离可还原、周报与沉淀",
    long_description=open("README.md", "r", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    packages=find_packages(include=["steward", "steward.*"]),
    package_data={"steward": ["templates/dsh/*", "templates/dsh/locale/*", "templates/dsh/docs/*"]},
    python_requires=">=3.6",
    entry_points={"console_scripts": ["steward=steward.cli:main"]},
    classifiers=[
        "Environment :: Console",
        "Operating System :: Microsoft :: Windows",
        "Operating System :: POSIX",
        "Programming Language :: Python :: 3",
        "Topic :: Utilities",
    ],
)
