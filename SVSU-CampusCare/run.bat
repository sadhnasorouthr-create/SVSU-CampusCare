@echo off
python -m venv venv
call venv\Scripts\activate
pip install -r requirements.txt
start http://127.0.0.1:5000
rem demo Coordinator / HOD / DN logins, for local use only
if not defined DEMO_STAFF set DEMO_STAFF=1
python app.py
