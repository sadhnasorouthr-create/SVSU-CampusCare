#!/bin/bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
export DEMO_STAFF="${DEMO_STAFF:-1}"   # demo Coordinator / HOD / DN logins, local use only
python app.py
