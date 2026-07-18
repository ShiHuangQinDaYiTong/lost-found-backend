import os
import re
from datetime import datetime

from flask import Flask, jsonify, request
import json as _json
from flask_cors import CORS
from postgrest.exceptions import APIError
from supabase import create_client
from dotenv import load_dotenv

# 加载 .env 文件中的环境变量，便于本地开发时配置 Supabase
load_dotenv()

app = Flask(__name__)

# 开启跨域支持，允许前端页面访问后端接口
CORS(app, resources={r"/api/*": {"origins": "*"}})

# 从环境变量中读取 Supabase 配置
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = (
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    or os.getenv("SUPABASE_ANON_KEY")
    or os.getenv("SUPABASE_KEY")
)
TABLE_NAME = os.getenv("SUPABASE_TABLE_NAME", "lost_items")


def get_supabase_client():
    """获取 Supabase 客户端实例，缺少配置时抛出明确异常。"""
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError(
            "缺少 Supabase 配置，请在环境变量中设置 SUPABASE_URL 和 SUPABASE_SERVICE_ROLE_KEY 或 SUPABASE_ANON_KEY"
        )
    return create_client(SUPABASE_URL, SUPABASE_KEY)


def parse_request_data():
    """解析请求体，兼容 JSON、表单、以及含反斜杠转义的 PowerShell JSON。"""
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data

    form_data = request.form.to_dict(flat=True)
    if form_data:
        return form_data

    raw = request.get_data(as_text=True) or ""
    if raw:
        try:
            return _json.loads(raw)
        except Exception:
            # PowerShell curl 可能会把 JSON 引号转义成 \"，尝试去掉转义再解析
            try:
                cleaned = raw.replace('\\"', '"')
                return _json.loads(cleaned)
            except Exception:
                pass

    return {}


def insert_item_robust(client, table_name, item):
    """尝试插入数据，若出现缺失列错误则删除该列后重试。"""
    while True:
        try:
            response = client.from_(table_name).insert(item).execute()
            return response
        except APIError as api_error:
            error_body = api_error.args[0] if api_error.args else {}
            error_message = (
                error_body.get('message', '') if isinstance(error_body, dict) else str(api_error)
            )
            missing_cols = re.findall(r"Could not find the '(.+?)' column", error_message)
            if not missing_cols:
                raise

            removed = False
            for missing_col in missing_cols:
                if missing_col in item:
                    item.pop(missing_col, None)
                    removed = True
            if not removed:
                raise


from werkzeug.exceptions import HTTPException

@app.errorhandler(Exception)
def handle_exception(error):
    """统一捕获异常，并以 JSON 的形式返回错误信息。"""
    message = str(error)
    status_code = 500
    if isinstance(error, HTTPException):
        message = error.description
        status_code = error.code or 500

    return jsonify({
        "success": False,
        "error": message
    }), status_code


@app.route("/api/get-items", methods=["GET"])
def get_items():
    """获取全部失物列表。"""
    client = get_supabase_client()

    # 从 Supabase 表中查询实际存在的字段（与数据库列名保持一致）
    response = client.from_(TABLE_NAME).select("id,title,type,campus,contact,desc,created_at").order("created_at", desc=True).execute()

    items = response.data if hasattr(response, "data") else []

    return jsonify({
        "success": True,
        "count": len(items),
        "data": items
    })


@app.route("/api/add-items", methods=["POST"])
def add_items():
    """新增失物信息，支持接收表单参数。"""
    client = get_supabase_client()

    # 优先读取 form 表单数据；如果没有则尝试读取 JSON 数据
    form_data = request.form.to_dict(flat=True)
    json_data = request.get_json(silent=True) or {}
    data = {**json_data, **form_data}

    # DEBUG: 打印接收到的原始数据，便于调试字段映射问题
    print('DEBUG received payload:', data)

    # 将前端字段映射为数据库中的列名（title, campus, desc）
    item = {
        "title": data.get("name") or data.get("title") or "未命名物品",
        "type": data.get("type") or "其他",
        "campus": data.get("location") or data.get("campus") or "",
        "contact": data.get("contact") or "",
        "created_at": datetime.utcnow().isoformat()
    }

    # 如果前端传了描述信息，映射到 desc 列
    if data.get("description"):
        item["desc"] = data.get("description")

    if data.get("status"):
        item["status"] = data.get("status")

    # 插入数据到 Supabase，遇到缺失列错误时自动清理字段并重试
    try:
        response = insert_item_robust(client, TABLE_NAME, item)
        inserted_item = response.data[0] if hasattr(response, "data") and response.data else item
    except APIError as api_error:
        error_body = api_error.args[0] if api_error.args else {}
        error_message = error_body.get('message', str(api_error)) if isinstance(error_body, dict) else str(api_error)
        return jsonify({
            "success": False,
            "error": error_message
        }), 500

    return jsonify({
        "success": True,
        "message": "物品信息新增成功",
        "data": inserted_item,
        "received": data
    }), 201


@app.route("/api/get-item", methods=["GET"])
@app.route("/api/get-item/<item_id>", methods=["GET"])
def get_item(item_id=None):
    """根据 id 查询单条物品详情。"""
    client = get_supabase_client()

    if not item_id:
        item_id = request.args.get("id") or request.args.get("item_id")

    if not item_id:
        return jsonify({
            "success": False,
            "message": "未提供 item id"
        }), 400

    # 通过 id 字段查询单条记录，只拉取数据库实际存在的基础字段
    response = client.from_(TABLE_NAME).select("id,title,type,campus,contact,desc,created_at").eq("id", item_id).single().execute()

    item = response.data if hasattr(response, "data") else None

    if not item:
        return jsonify({
            "success": False,
            "message": "未找到该物品"
        }), 404

    return jsonify({
        "success": True,
        "data": item
    })


@app.route("/api/update-item", methods=["POST", "PUT"])
@app.route("/api/update-item/<item_id>", methods=["POST", "PUT"])
def update_item(item_id=None):
    """更新指定失物记录。"""
    client = get_supabase_client()

    data = parse_request_data()

    if not item_id:
        item_id = data.get('id') or data.get('item_id')

    print('DEBUG update_item item_id:', item_id)
    print('DEBUG update_item payload:', data)
    # 如果携带 debug 查询参数，直接返回解析后的 payload 和原始请求体，便于调试
    if request.args.get('debug') == '1':
        return jsonify({
            'success': True,
            'payload': data,
            'raw': request.get_data(as_text=True)
        })
    item = {
        "title": data.get("name") or data.get("title"),
        "type": data.get("type"),
        "campus": data.get("location") or data.get("campus"),
        "contact": data.get("contact"),
        "desc": data.get("description"),
    }

    # 删除所有 undefined/None 字段，避免覆盖已有值
    item = {key: value for key, value in item.items() if value is not None}

    if not item:
        return jsonify({
            "success": False,
            "message": "未提供更新字段"
        }), 400

    response = client.from_(TABLE_NAME).update(item).eq("id", item_id).select("*").execute()

    print('DEBUG update_item response_error:', getattr(response, 'error', None))
    print('DEBUG update_item response_data:', getattr(response, 'data', None))

    if getattr(response, "error", None):
        return jsonify({
            "success": False,
            "message": response.error.message or "更新失败"
        }), 500

    updated_data = response.data if hasattr(response, "data") else None
    if not updated_data:
        return jsonify({
            "success": False,
            "message": "未找到该记录，更新失败"
        }), 404

    return jsonify({
        "success": True,
        "message": "更新成功",
        "data": updated_data[0] if isinstance(updated_data, list) else updated_data
    })


@app.route("/api/delete-item", methods=["POST", "DELETE"])
@app.route("/api/delete-item/<item_id>", methods=["POST", "DELETE"])
def delete_item(item_id=None):
    """删除指定失物记录。"""
    client = get_supabase_client()

    data = parse_request_data()
    if not item_id:
        item_id = data.get('id') or data.get('item_id')

    print('DEBUG delete_item item_id:', item_id)

    # 如果有评论记录，先删除评论，再删除认领记录，避免外键约束导致删除失败
    comment_delete = client.from_('comments').delete().eq('item_id', item_id).execute()
    print('DEBUG delete_item comment_delete_error:', getattr(comment_delete, 'error', None))
    print('DEBUG delete_item comment_delete_data:', getattr(comment_delete, 'data', None))
    if getattr(comment_delete, 'error', None):
        return jsonify({
            "success": False,
            "message": comment_delete.error.message or "删除评论记录失败"
        }), 500

    claim_delete = client.from_('claim_record').delete().eq('item_id', item_id).execute()
    print('DEBUG delete_item claim_delete_error:', getattr(claim_delete, 'error', None))
    print('DEBUG delete_item claim_delete_data:', getattr(claim_delete, 'data', None))
    if getattr(claim_delete, 'error', None):
        return jsonify({
            "success": False,
            "message": claim_delete.error.message or "删除认领记录失败"
        }), 500

    response = client.from_(TABLE_NAME).delete().eq("id", item_id).select("*").execute()

    print('DEBUG delete_item response_error:', getattr(response, 'error', None))
    print('DEBUG delete_item response_data:', getattr(response, 'data', None))

    if getattr(response, "error", None):
        return jsonify({
            "success": False,
            "message": response.error.message or "删除失败"
        }), 500

    deleted_data = response.data if hasattr(response, "data") else None
    if not deleted_data:
        return jsonify({
            "success": False,
            "message": "未找到该记录，删除失败"
        }), 404

    return jsonify({
        "success": True,
        "message": "删除成功",
        "data": deleted_data[0] if isinstance(deleted_data, list) else deleted_data
    })


@app.route("/api/update-item-body", methods=["POST"])
def update_item_body():
    """通过 POST body 更新指定失物记录（回退接口，兼容浏览器对 PUT 的限制）。"""
    client = get_supabase_client()
    data = parse_request_data()
    item_id = data.get('id') or data.get('item_id')
    print('DEBUG update_item_body item_id:', item_id)
    print('DEBUG update_item_body payload:', data)

    if not item_id:
        return jsonify({"success": False, "message": "未提供 item id"}), 400

    item = {
        "title": data.get("name") or data.get("title"),
        "type": data.get("type"),
        "campus": data.get("location") or data.get("campus"),
        "contact": data.get("contact"),
        "desc": data.get("description"),
    }

    item = {k: v for k, v in item.items() if v is not None}
    if not item:
        return jsonify({"success": False, "message": "未提供更新字段"}), 400

    response = client.from_(TABLE_NAME).update(item).eq("id", item_id).select("*").execute()
    print('DEBUG update_item_body response_error:', getattr(response, 'error', None))
    print('DEBUG update_item_body response_data:', getattr(response, 'data', None))

    if getattr(response, "error", None):
        return jsonify({"success": False, "message": response.error.message or "更新失败"}), 500

    updated_data = response.data if hasattr(response, "data") else None
    if not updated_data:
        return jsonify({"success": False, "message": "未找到该记录，更新失败"}), 404

    return jsonify({"success": True, "message": "更新成功", "data": updated_data[0] if isinstance(updated_data, list) else updated_data})


@app.route("/api/delete-item-body", methods=["POST"])
def delete_item_body():
    """通过 POST body 删除指定失物记录（回退接口）。"""
    client = get_supabase_client()
    data = parse_request_data()
    item_id = data.get('id') or data.get('item_id')
    print('DEBUG delete_item_body item_id:', item_id)

    if not item_id:
        return jsonify({"success": False, "message": "未提供 item id"}), 400

    # 先删除该物品对应的评论和认领记录，避免外键约束失败
    comment_delete = client.from_('comments').delete().eq('item_id', item_id).execute()
    print('DEBUG delete_item_body comment_delete_error:', getattr(comment_delete, 'error', None))
    print('DEBUG delete_item_body comment_delete_data:', getattr(comment_delete, 'data', None))
    if getattr(comment_delete, 'error', None):
        return jsonify({"success": False, "message": comment_delete.error.message or "删除评论记录失败"}), 500

    claim_delete = client.from_('claim_record').delete().eq('item_id', item_id).execute()
    print('DEBUG delete_item_body claim_delete_error:', getattr(claim_delete, 'error', None))
    print('DEBUG delete_item_body claim_delete_data:', getattr(claim_delete, 'data', None))
    if getattr(claim_delete, 'error', None):
        return jsonify({"success": False, "message": claim_delete.error.message or "删除认领记录失败"}), 500

    response = client.from_(TABLE_NAME).delete().eq("id", item_id).select("*").execute()
    print('DEBUG delete_item_body response_error:', getattr(response, 'error', None))
    print('DEBUG delete_item_body response_data:', getattr(response, 'data', None))

    if getattr(response, "error", None):
        return jsonify({"success": False, "message": response.error.message or "删除失败"}), 500

    deleted_data = response.data if hasattr(response, "data") else None
    if not deleted_data:
        return jsonify({"success": False, "message": "未找到该记录，删除失败"}), 404

    return jsonify({"success": True, "message": "删除成功", "data": deleted_data[0] if isinstance(deleted_data, list) else deleted_data})

@app.route('/')
def index():
    return "Flask Backend Running OK"
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)

