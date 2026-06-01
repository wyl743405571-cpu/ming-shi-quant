#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WSGI entry point for Gunicorn
"""
import sys
import os

# 添加项目目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import app

if __name__ == "__main__":
    app.run()
