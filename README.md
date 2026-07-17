# Flask Supabase 后端服务

## 安装依赖

```bash
pip install flask flask-cors supabase python-dotenv
```

## 环境变量

在项目根目录创建 `.env` 文件，并填入以下内容：

```env
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
SUPABASE_TABLE_NAME=items
```

## 启动服务

```bash
python app.py
```

服务将运行在：
- http://127.0.0.1:5000

## 接口说明

- GET /api/get-items：获取全部失物列表
- POST /api/add-items：新增失物信息，支持 form 表单或 JSON 提交
- GET /api/get-item/<item_id>：根据 id 查询单条物品详情
