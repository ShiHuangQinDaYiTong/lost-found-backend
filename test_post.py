import json
import urllib.request
url='http://127.0.0.1:5000/api/add-items'
payload={"name":"测试书包_py","type":"书包","location":"图书馆","contact":"19900001114","description":"这是py发送的描述"}
data=json.dumps(payload).encode('utf-8')
req=urllib.request.Request(url, data=data, headers={'Content-Type':'application/json'})
with urllib.request.urlopen(req) as r:
    print(r.read().decode())
