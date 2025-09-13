import http.server
import socketserver
import http.server
import json
import sqlite3
import os
import re
import time
from urllib.parse import parse_qs, urlparse
import datetime
from functools import wraps

PORT = 8888

# 简单的API密钥认证
ADMIN_API_KEY = "admin123456"  # 建议在实际环境中使用更复杂的密钥

# 安全配置
MAX_REQUEST_SIZE = 10 * 1024 * 1024  # 限制请求大小为10MB
RATE_LIMIT_WINDOW = 60  # 60秒内的请求数限制
RATE_LIMIT_COUNT = 30  # 60秒内最多30个请求

# 用于存储请求记录的字典
request_logs = {}

# 简单的日志记录函数
def log_request(method, path, status_code, client_address):
    timestamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    print(f"[{timestamp}] {client_address[0]}:{client_address[1]} - {method} {path} - {status_code}")

# 速率限制装饰器
def rate_limit(func):
    @wraps(func)
    def wrapper(self, *args, **kwargs):
        client_ip = self.client_address[0]
        current_time = time.time()
        
        # 清理过期的请求记录
        if client_ip in request_logs:
            request_logs[client_ip] = [t for t in request_logs[client_ip] if current_time - t < RATE_LIMIT_WINDOW]
        else:
            request_logs[client_ip] = []
        
        # 检查是否超过限制
        if len(request_logs[client_ip]) >= RATE_LIMIT_COUNT:
            self.send_response(429)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps({"error": "请求过于频繁，请稍后再试"}).encode('utf-8'))
            log_request(self.command, self.path, 429, self.client_address)
            return
        
        # 记录请求时间
        request_logs[client_ip].append(current_time)
        
        # 执行原始函数
        return func(self, *args, **kwargs)
    return wrapper

# 管理员认证装饰器
def admin_auth_required(func):
    @wraps(func)
    def wrapper(self, *args, **kwargs):
        # 检查API密钥
        auth_header = self.headers.get('Authorization')
        if not auth_header or not auth_header.startswith('Bearer ') or auth_header[7:] != ADMIN_API_KEY:
            self.send_response(401)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps({"error": "未授权访问"}).encode('utf-8'))
            log_request(self.command, self.path, 401, self.client_address)
            return
        
        # 执行原始函数
        return func(self, *args, **kwargs)
    return wrapper

# 输入验证函数
def validate_order_data(data):
    errors = []
    
    # 验证服务列表
    if not data.get('services') or not isinstance(data.get('services'), list) or len(data.get('services')) == 0:
        errors.append("请至少选择一项服务")
    
    # 验证总价
    if not data.get('totalPrice') or not isinstance(data.get('totalPrice'), (int, float)) or data.get('totalPrice') <= 0:
        errors.append("请提供有效的总价")
    
    # 验证游戏ID
    if not data.get('gameId') or not isinstance(data.get('gameId'), str) or len(data.get('gameId').strip()) == 0:
        errors.append("请提供有效的游戏ID")
    
    # 验证联系方式
    if not data.get('contactInfo') or not isinstance(data.get('contactInfo'), str) or len(data.get('contactInfo').strip()) == 0:
        errors.append("请提供有效的联系方式")
    
    # 验证付款单号
    if not data.get('paymentId') or not isinstance(data.get('paymentId'), str) or len(data.get('paymentId').strip()) == 0:
        errors.append("请提供有效的付款单号")
    
    # 验证备注（可选字段，只检查类型）
    if 'notes' in data and not isinstance(data.get('notes'), str):
        errors.append("备注必须是文本")
    
    return errors

# 初始化数据库
def init_db():
    conn = sqlite3.connect('orders.db')
    cursor = conn.cursor()
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        services TEXT NOT NULL,
        total_price REAL NOT NULL,
        game_id TEXT NOT NULL,
        contact_info TEXT NOT NULL,
        notes TEXT,
        order_time TEXT NOT NULL,
        status TEXT DEFAULT '待处理',
        payment_id TEXT,
        payment_status TEXT DEFAULT '未付款'
    )
    ''')
    conn.commit()
    # 检查是否需要添加缺失的列
    cursor.execute("PRAGMA table_info(orders)")
    columns = [column[1] for column in cursor.fetchall()]
    if 'payment_id' not in columns:
        cursor.execute("ALTER TABLE orders ADD COLUMN payment_id TEXT")
        print("已添加payment_id列")
    if 'payment_status' not in columns:
        cursor.execute("ALTER TABLE orders ADD COLUMN payment_status TEXT DEFAULT '未付款'")
        print("已添加payment_status列")
    conn.commit()
    conn.close()

# 自定义HTTP请求处理器
class RequestHandler(http.server.BaseHTTPRequestHandler):
    # 处理连接中止等错误的包装器
    def _wrap_wfile_write(self, func):
        try:
            func()
        except (ConnectionAbortedError, BrokenPipeError):
            print(f"客户端连接已中止: {self.client_address}")
        except Exception as e:
            print(f"写入响应时出错: {str(e)}")
    # 处理CORS
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    # 处理GET请求
    @rate_limit
    def do_GET(self):
        parsed_path = urlparse(self.path)
        path = parsed_path.path
        
        # 处理订单管理页面
        if path == '/admin':
            # 检查是否提供了正确的API密钥作为查询参数
            query_params = parse_qs(parsed_path.query)
            if 'api_key' not in query_params or query_params['api_key'][0] != ADMIN_API_KEY:
                self.send_response(401)
                self.send_header('Content-type', 'text/html')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write('未授权访问 - 请提供有效的API密钥'.encode('utf-8'))
                log_request(self.command, self.path, 401, self.client_address)
                return
            
            self.send_response(200)
            self.send_header('Content-type', 'text/html')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            
            admin_page = self.get_admin_page()
            self._wrap_wfile_write(lambda: self.wfile.write(admin_page.encode('utf-8')))
            log_request(self.command, self.path, 200, self.client_address)
            return
        
        # 获取所有订单（需要管理员认证）
        elif path == '/api/orders':
            self.do_get_orders()
            return
        
        # 静态文件服务 - 处理HTML、CSS、JS、图片等文件
        else:
            # 处理URL编码的特殊字符，正确解码文件路径
            decoded_path = parsed_path.path[1:]  # 去掉开头的斜杠
            
            # 如果路径为空，默认显示index(1).html
            if not decoded_path:
                decoded_path = 'index(1).html'
            
            # 构建完整的文件路径
            file_path = os.path.join(os.getcwd(), decoded_path)
            
            # 确保文件路径在当前工作目录内，防止路径遍历攻击
            file_path = os.path.normpath(file_path)
            cwd = os.path.normpath(os.getcwd())
            
            if not file_path.startswith(cwd):
                self.send_error(403, '访问被拒绝')
                log_request(self.command, self.path, 403, self.client_address)
                return
            
            # 检查文件是否存在
            if os.path.isfile(file_path):
                # 根据文件扩展名设置Content-Type
                content_type = self._get_content_type(file_path)
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Cache-Control', 'no-cache')  # 禁用缓存以便调试
                self.end_headers()
                
                # 读取文件并发送内容
                try:
                    with open(file_path, 'rb') as f:
                        # 使用分块读取大文件
                        chunk_size = 8192
                        while True:
                            chunk = f.read(chunk_size)
                            if not chunk:
                                break
                            self._wrap_wfile_write(lambda chunk=chunk: self.wfile.write(chunk))
                except IOError as e:
                    self.send_error(500, f'读取文件失败: {str(e)}')
                    log_request(self.command, self.path, 500, self.client_address)
                log_request(self.command, self.path, 200, self.client_address)
            else:
                # 文件不存在，返回404错误
                self.send_response(404)
                self.send_header('Content-type', 'application/json')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": "请求的资源不存在"}).encode('utf-8')))
                log_request(self.command, self.path, 404, self.client_address)
    
    # 获取所有订单（分离出来以便装饰器可以应用）
    @admin_auth_required
    def do_get_orders(self):
        try:
            conn = sqlite3.connect('orders.db')
            conn.row_factory = sqlite3.Row  # 使用Row对象，便于通过列名访问
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM orders ORDER BY id DESC')
            orders = cursor.fetchall()
            conn.close()
            
            # 转换为JSON格式
            orders_list = []
            for order in orders:
                try:
                    services = json.loads(order['services'])
                except json.JSONDecodeError:
                    services = []  # 处理JSON解析错误
                
                orders_list.append({
                    'id': order['id'],
                    'services': services,
                    'total_price': float(order['total_price']),
                    'game_id': order['game_id'],
                    'contact_info': order['contact_info'],
                    'notes': order['notes'],
                    'order_time': order['order_time'],
                    'status': order['status'],
                    'payment_id': order['payment_id'],
                    'payment_status': order['payment_status']
                })
            
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self._wrap_wfile_write(lambda: self.wfile.write(json.dumps(orders_list).encode('utf-8')))
            log_request(self.command, self.path, 200, self.client_address)
        except Exception as e:
            self.handle_server_error(str(e))

    # 处理POST请求
    @rate_limit
    def do_POST(self):
        try:
            # 限制请求大小
            if int(self.headers.get('Content-Length', 0)) > MAX_REQUEST_SIZE:
                self.send_response(413)
                self.send_header('Content-type', 'application/json')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": "请求体过大"}).encode('utf-8')))
                log_request(self.command, self.path, 413, self.client_address)
                return
            
            content_length = int(self.headers.get('Content-Length', 0))
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            
            # 处理订单提交
            if self.path == '/api/orders':
                # 验证订单数据
                validation_errors = validate_order_data(data)
                if validation_errors:
                    self.send_response(400)
                    self.send_header('Content-type', 'application/json')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": "、".join(validation_errors)}).encode('utf-8')))
                    log_request(self.command, self.path, 400, self.client_address)
                    return
                
                # 保存订单到数据库
                try:
                    conn = sqlite3.connect('orders.db')
                    cursor = conn.cursor()
                    
                    services_json = json.dumps(data['services'])
                    order_time = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    
                    # 使用用户输入的付款单号
                    payment_id = data['paymentId']
                    
                    # 使用参数化查询防止SQL注入
                    cursor.execute(
                        "INSERT INTO orders (services, total_price, game_id, contact_info, notes, order_time, payment_id, payment_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (services_json, data['totalPrice'], data['gameId'], data['contactInfo'], data['notes'], order_time, payment_id, "未付款")
                    )
                    
                    order_id = cursor.lastrowid
                    conn.commit()
                    conn.close()
                    
                    # 返回订单ID、付款单号和成功消息
                    response = {
                        'orderId': order_id,
                        'paymentId': payment_id,
                        'message': '订单提交成功，请进行付款',
                        'timestamp': order_time
                    }
                    self.send_response(201)  # 使用201 Created状态码
                    self.send_header('Content-type', 'application/json')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self._wrap_wfile_write(lambda: self.wfile.write(json.dumps(response).encode('utf-8')))
                    log_request(self.command, self.path, 201, self.client_address)
                except sqlite3.Error as e:
                    self.handle_server_error(f"数据库错误: {str(e)}")
                return
            
            # 404错误
            self.send_response(404)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": "请求的资源不存在"}).encode('utf-8')))
            log_request(self.command, self.path, 404, self.client_address)
        except json.JSONDecodeError:
            self.send_response(400)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": "无效的JSON格式"}).encode('utf-8')))
            log_request(self.command, self.path, 400, self.client_address)
        except Exception as e:
            self.handle_server_error(str(e))
            
    # 根据文件扩展名获取Content-Type
    def _get_content_type(self, file_path):
        # 简单的MIME类型映射
        mime_types = {
            '.html': 'text/html',
            '.css': 'text/css',
            '.js': 'application/javascript',
            '.json': 'application/json',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.gif': 'image/gif',
            '.svg': 'image/svg+xml',
            '.ico': 'image/x-icon',
            '.txt': 'text/plain'
        }
        
        # 获取文件扩展名并转换为小写
        _, ext = os.path.splitext(file_path.lower())
        
        # 返回对应的Content-Type，如果没有匹配的扩展名则返回默认值
        return mime_types.get(ext, 'application/octet-stream')
    
    # 处理服务器错误的辅助方法
    def handle_server_error(self, error_message):
        print(f"服务器错误: {error_message}")
        self.send_response(500)
        self.send_header('Content-type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": "服务器内部错误，请稍后再试"}).encode('utf-8')))
        log_request(self.command, self.path, 500, self.client_address)

    # 处理PUT请求（更新订单状态）
    @rate_limit
    def do_PUT(self):
        try:
            # 限制请求大小
            if int(self.headers.get('Content-Length', 0)) > MAX_REQUEST_SIZE:
                self.send_response(413)
                self.send_header('Content-type', 'application/json')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(json.dumps({"error": "请求体过大"}).encode('utf-8'))
                log_request(self.command, self.path, 413, self.client_address)
                return
            
            parsed_path = urlparse(self.path)
            path = parsed_path.path
            
            if path.startswith('/api/orders/'):
                # 提取订单ID
                order_id = path.split('/')[-1]
                
                # 验证订单ID是否为数字
                if not order_id.isdigit():
                    self.send_response(400)
                    self.send_header('Content-type', 'application/json')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": "无效的订单ID"}).encode('utf-8')))
                    log_request(self.command, self.path, 400, self.client_address)
                    return
                
                # 读取请求体
                content_length = int(self.headers.get('Content-Length', 0))
                put_data = self.rfile.read(content_length)
                data = json.loads(put_data.decode('utf-8'))
                
                # 验证状态字段
                valid_statuses = ['待处理', '处理中', '已完成', '已取消']
                new_status = data.get('status', '待处理')
                
                if new_status not in valid_statuses:
                    self.send_response(400)
                    self.send_header('Content-type', 'application/json')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": f"无效的状态值。有效的状态值为: {', '.join(valid_statuses)}"}).encode('utf-8')))
                    log_request(self.command, self.path, 400, self.client_address)
                    return
                
                # 更新订单状态
                try:
                    conn = sqlite3.connect('orders.db')
                    cursor = conn.cursor()
                    
                    # 使用参数化查询
                    cursor.execute(
                        "UPDATE orders SET status = ? WHERE id = ?",
                        (new_status, order_id)
                    )
                    
                    # 检查是否有行被更新
                    if cursor.rowcount == 0:
                        conn.close()
                        self.send_response(404)
                        self.send_header('Content-type', 'application/json')
                        self.send_header('Access-Control-Allow-Origin', '*')
                        self.end_headers()
                        self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({"error": "未找到指定的订单"}).encode('utf-8')))
                        log_request(self.command, self.path, 404, self.client_address)
                        return
                    
                    conn.commit()
                    conn.close()
                    
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self._wrap_wfile_write(lambda: self.wfile.write(json.dumps({'success': True, 'message': '订单状态已更新'}).encode('utf-8')))
                    log_request(self.command, self.path, 200, self.client_address)
                except sqlite3.Error as e:
                    self.handle_server_error(f"数据库错误: {str(e)}")
                return
            
            # 404错误
            self.send_response(404)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps({"error": "请求的资源不存在"}).encode('utf-8'))
            log_request(self.command, self.path, 404, self.client_address)
        except json.JSONDecodeError:
            self.send_response(400)
            self.send_header('Content-type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps({"error": "无效的JSON格式"}).encode('utf-8'))
            log_request(self.command, self.path, 400, self.client_address)
        except Exception as e:
            self.handle_server_error(str(e))

    # 生成管理员页面
    def get_admin_page(self):
        return '''
        <!DOCTYPE html>
        <html lang="zh-CN">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>订单管理系统</title>
            <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/4.7.0/css/font-awesome.min.css">
            <style>
                :root {
                    --primary-color: #ff6b00;
                    --accent-color: #ff6b00;
                    --dark-color: #333;
                    --light-color: #fff;
                    --gray-color: #f5f5f5;
                    --gray-dark-color: #666;
                    --gray-light-color: #e0e0e0;
                    --success-color: #4caf50;
                    --warning-color: #ff9800;
                    --danger-color: #f44336;
                }
                
                * {
                    margin: 0;
                    padding: 0;
                    box-sizing: border-box;
                }
                
                body {
                    font-family: 'Arial', sans-serif;
                    line-height: 1.6;
                    color: var(--dark-color);
                    background-color: var(--gray-color);
                    padding: 20px;
                }
                
                .container {
                    max-width: 1200px;
                    margin: 0 auto;
                    background-color: var(--light-color);
                    padding: 20px;
                    border-radius: 8px;
                    box-shadow: 0 0 10px rgba(0, 0, 0, 0.1);
                }
                
                h1 {
                    color: var(--primary-color);
                    margin-bottom: 20px;
                    text-align: center;
                }
                
                .orders-table {
                    width: 100%;
                    border-collapse: collapse;
                    margin-bottom: 20px;
                }
                
                .orders-table th, .orders-table td {
                    padding: 12px;
                    text-align: left;
                    border-bottom: 1px solid var(--gray-light-color);
                }
                
                .orders-table th {
                    background-color: var(--gray-color);
                    font-weight: bold;
                }
                
                .orders-table tr:hover {
                    background-color: var(--gray-color);
                }
                
                .status {
                    padding: 4px 8px;
                    border-radius: 4px;
                    font-size: 14px;
                    font-weight: bold;
                }
                
                .status-pending {
                    background-color: var(--warning-color);
                    color: var(--light-color);
                }
                
                .status-processing {
                    background-color: var(--primary-color);
                    color: var(--light-color);
                }
                
                .status-completed {
                    background-color: var(--success-color);
                    color: var(--light-color);
                }
                
                .status-cancelled {
                    background-color: var(--danger-color);
                    color: var(--light-color);
                }
                
                .action-buttons {
                    display: flex;
                    gap: 5px;
                }
                
                .btn {
                    padding: 5px 10px;
                    border: none;
                    border-radius: 4px;
                    cursor: pointer;
                    font-size: 14px;
                    transition: background-color 0.3s;
                }
                
                .btn-primary {
                    background-color: var(--primary-color);
                    color: var(--light-color);
                }
                
                .btn-primary:hover {
                    background-color: #e65c00;
                }
                
                .btn-success {
                    background-color: var(--success-color);
                    color: var(--light-color);
                }
                
                .btn-success:hover {
                    background-color: #45a049;
                }
                
                .btn-danger {
                    background-color: var(--danger-color);
                    color: var(--light-color);
                }
                
                .btn-danger:hover {
                    background-color: #da190b;
                }
                
                .service-item {
                    padding: 2px 0;
                }
                
                .no-orders {
                    text-align: center;
                    padding: 40px;
                    color: var(--gray-dark-color);
                }
                
                .order-details {
                    margin-top: 10px;
                    padding-top: 10px;
                    border-top: 1px solid var(--gray-light-color);
                }
            </style>
        </head>
        <body>
            <div class="container">
                <h1><i class="fa fa-cubes"></i> 订单管理系统</h1>
                <table class="orders-table">
                    <thead>
                        <tr>
                            <th>订单号</th>
                            <th>订单时间</th>
                            <th>游戏ID</th>
                            <th>联系方式</th>
                            <th>服务</th>
                            <th>总价</th>
                            <th>备注</th>
                            <th>付款单号</th>
                            <th>付款状态</th>
                            <th>订单状态</th>
                            <th>操作</th>
                        </tr>
                    </thead>
                    <tbody id="orders-list">
                        <!-- 订单列表将通过JavaScript动态生成 -->
                        <tr class="no-orders">
                            <td colspan="9">加载订单中...</td>
                        </tr>
                    </tbody>
                </table>
            </div>
            
            <script>
                // 获取订单列表
                function getOrders() {
                    // 使用正确的端口和添加认证头
                            fetch('http://localhost:8888/api/orders', {
                                headers: {
                                    'Authorization': 'Bearer "+ADMIN_API_KEY+"'
                                }
                            })
                        .then(response => {
                            if (!response.ok) {
                                throw new Error(`HTTP错误! 状态码: ${response.status}`);
                            }
                            return response.json();
                        })
                        .then(orders => {
                            const ordersList = document.getElementById('orders-list');
                            
                            if (orders.length === 0) {
                                ordersList.innerHTML = '<tr class="no-orders"><td colspan="9">暂无订单</td></tr>';
                                return;
                            }
                            
                            ordersList.innerHTML = '';
                            
                            orders.forEach(order => {
                                const row = document.createElement('tr');
                                
                                // 格式化服务列表
                                const servicesHtml = order.services.map(service => 
                                    `<div class="service-item">${service.name} - ¥${service.price.toFixed(2)}</div>`
                                ).join('');
                                
                                // 设置状态样式
                                let statusClass = '';
                                switch(order.status) {
                                    case '待处理':
                                        statusClass = 'status-pending';
                                        break;
                                    case '处理中':
                                        statusClass = 'status-processing';
                                        break;
                                    case '已完成':
                                        statusClass = 'status-completed';
                                        break;
                                    case '已取消':
                                        statusClass = 'status-cancelled';
                                        break;
                                }
                                
                                // 付款状态样式
                                let paymentStatusClass = '';
                                switch(order.payment_status) {
                                    case '已付款':
                                        paymentStatusClass = 'status-completed';
                                        break;
                                    case '未付款':
                                        paymentStatusClass = 'status-pending';
                                        break;
                                    default:
                                        paymentStatusClass = 'status-processing';
                                }
                                
                                row.innerHTML = `
                                    <td>${order.id}</td>
                                    <td>${order.order_time}</td>
                                    <td>${order.game_id}</td>
                                    <td>${order.contact_info}</td>
                                    <td>
                                        ${servicesHtml}
                                    </td>
                                    <td>¥${order.total_price.toFixed(2)}</td>
                                    <td>${order.notes || '-'}</td>
                                    <td>${order.payment_id || '-'}</td>
                                    <td><span class="status ${paymentStatusClass}">${order.payment_status}</span></td>
                                    <td><span class="status ${statusClass}">${order.status}</span></td>
                                    <td class="action-buttons">
                                        <button class="btn btn-primary" onclick="updateStatus(${order.id}, '处理中')">处理中</button>
                                        <button class="btn btn-success" onclick="updateStatus(${order.id}, '已完成')">已完成</button>
                                        <button class="btn btn-danger" onclick="updateStatus(${order.id}, '已取消')">取消</button>
                                    </td>
                                `;
                                
                                ordersList.appendChild(row);
                            });
                        })
                        .catch(error => {
                            console.error('获取订单失败:', error);
                            document.getElementById('orders-list').innerHTML = '<tr class="no-orders"><td colspan="9">获取订单失败</td></tr>';
                        });
                }
                
                // 更新订单状态
                function updateStatus(orderId, status) {
                    if (confirm(`确定要将订单 ${orderId} 状态更新为 ${status} 吗？`)) {
                        fetch(`http://localhost:8888/api/orders/${orderId}`, {
                            method: 'PUT',
                            headers: {
                                'Content-Type': 'application/json'
                            },
                            body: JSON.stringify({ status: status })
                        })
                        .then(response => response.json())
                        .then(() => {
                            alert('订单状态已更新');
                            getOrders(); // 重新加载订单列表
                        })
                        .catch(error => {
                            console.error('更新订单状态失败:', error);
                            alert('更新订单状态失败，请稍后重试');
                        });
                    }
                }
                
                // 页面加载时获取订单
                document.addEventListener('DOMContentLoaded', getOrders);
                
                // 每30秒自动刷新一次
                setInterval(getOrders, 30000);
            </script>
        </body>
        </html>
        '''

# 启动服务器
if __name__ == '__main__':
    # 初始化数据库
    init_db()
    
    # 创建服务器
    with socketserver.TCPServer(('', PORT), RequestHandler) as httpd:
        print(f'服务器已启动，监听端口 {PORT}')
        print(f'管理页面: http://localhost:{PORT}/admin')
        print(f'API端点: http://localhost:{PORT}/api/orders')
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print('服务器已停止')
            httpd.server_close()