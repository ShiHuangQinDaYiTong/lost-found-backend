import os
from datetime import datetime

from flask import Flask, jsonify, request
from flask_cors import CORS
from supabase import create_client
from dotenv import load_dotenv

# 加载 .env 文件中的环境变量，便于本地开发时配置 Supabase
load_dotenv()

app = Flask(__name__)

# 开启跨域支持，允许前端页面访问后端接口
CORS(app, resources={r"/api/*": {"origins": "*"}})

# 从环境变量中读取 Supabase 配置
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_ANON_KEY")
TABLE_NAME = os.getenv("SUPABASE_TABLE_NAME", "items")


def get_supabase_client():
    """获取 Supabase 客户端实例，缺少配置时抛出明确异常。"""
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError(
            "缺少 Supabase 配置，请在环境变量中设置 SUPABASE_URL 和 SUPABASE_SERVICE_ROLE_KEY 或 SUPABASE_ANON_KEY"
        )
    return create_client(SUPABASE_URL, SUPABASE_KEY)


@app.errorhandler(Exception)
def handle_exception(error):
    """统一捕获异常，并以 JSON 的形式返回错误信息。"""
    message = str(error)
    if hasattr(error, "description"):
        message = error.description

    return jsonify({
        "success": False,
        "error": message
    }), 500


@app.route("/api/get-items", methods=["GET"])
def get_items():
    """获取全部失物列表。"""
    client = get_supabase_client()

    # 从 Supabase 表中查询所有数据，按创建时间倒序排序
    response = client.from_(TABLE_NAME).select("*").order("created_at", desc=True).execute()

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

    # 如果前端提交的是表单字段，使用这些字段构造入库数据
    item = {
        "title": data.get("title") or data.get("name") or "未命名物品",
        "description": data.get("description") or "",
        "location": data.get("location") or "",
        "contact": data.get("contact") or "",
        "status": data.get("status") or "lost",
        "created_at": datetime.utcnow().isoformat()
    }

    # 插入数据到 Supabase
    response = client.from_(TABLE_NAME).insert(item).execute()

    inserted_item = response.data[0] if hasattr(response, "data") and response.data else item

    return jsonify({
        "success": True,
        "message": "物品信息新增成功",
        "data": inserted_item
    }), 201


@app.route("/api/get-item/<item_id>", methods=["GET"])
def get_item(item_id):
    """根据 id 查询单条物品详情。"""
    client = get_supabase_client()

    # 通过 id 字段查询单条记录
    response = client.from_(TABLE_NAME).select("*").eq("id", item_id).single().execute()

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


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
