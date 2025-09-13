const express = require('express');
const sqlite3 = require('sqlite3').verbose();
const bodyParser = require('body-parser');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;

// 中间件
app.use(bodyParser.json());
app.use(express.static(__dirname));
app.set('view engine', 'ejs');
app.set('views', path.join(__dirname, 'views'));

// 数据库连接
const db = new sqlite3.Database('./orders.db', (err) => {
    if (err) {
        console.error('无法连接到数据库:', err.message);
    } else {
        console.log('已连接到SQLite数据库');
    }
});

// 简单的身份验证中间件
const authMiddleware = (req, res, next) => {
    const authHeader = req.headers.authorization;
    if (!authHeader || authHeader !== 'Bearer admin123') {
        return res.status(401).json({ message: '未授权访问' });
    }
    next();
};

// 路由

// 首页
app.get('/', (req, res) => {
    res.sendFile(path.join(__dirname, 'index.html'));
});

// 点单页面
app.get('/order', (req, res) => {
    res.sendFile(path.join(__dirname, 'order.html'));
});

// 提交订单
app.post('/api/orders', (req, res) => {
    const { services, totalPrice, gameId, contactInfo, notes, orderTime } = req.body;
    
    // 验证必填字段
    if (!services || !totalPrice || !gameId || !contactInfo || !orderTime) {
        return res.status(400).json({ message: '缺少必要的订单信息' });
    }
    
    // 将服务列表转换为JSON字符串存储
    const servicesJson = JSON.stringify(services);
    
    // 插入订单到数据库
    db.run(
        `INSERT INTO orders (services, total_price, game_id, contact_info, notes, order_time) 
         VALUES (?, ?, ?, ?, ?, ?)`,
        [servicesJson, totalPrice, gameId, contactInfo, notes || null, orderTime],
        function (err) {
            if (err) {
                console.error('保存订单失败:', err.message);
                return res.status(500).json({ message: '保存订单失败' });
            }
            
            res.status(201).json({
                message: '订单提交成功',
                orderId: this.lastID
            });
        }
    );
});

// 获取所有订单（管理员功能）
app.get('/api/orders', authMiddleware, (req, res) => {
    db.all('SELECT * FROM orders ORDER BY id DESC', [], (err, rows) => {
        if (err) {
            console.error('查询订单失败:', err.message);
            return res.status(500).json({ message: '查询订单失败' });
        }
        
        // 解析services JSON字符串
        rows.forEach(row => {
            try {
                row.services = JSON.parse(row.services);
            } catch (e) {
                row.services = [];
            }
        });
        
        res.json(rows);
    });
});

// 获取特定订单（管理员功能）
app.get('/api/orders/:id', authMiddleware, (req, res) => {
    const { id } = req.params;
    
    db.get('SELECT * FROM orders WHERE id = ?', [id], (err, row) => {
        if (err) {
            console.error('查询订单失败:', err.message);
            return res.status(500).json({ message: '查询订单失败' });
        }
        
        if (!row) {
            return res.status(404).json({ message: '订单不存在' });
        }
        
        // 解析services JSON字符串
        try {
            row.services = JSON.parse(row.services);
        } catch (e) {
            row.services = [];
        }
        
        res.json(row);
    });
});

// 更新订单状态（管理员功能）
app.put('/api/orders/:id', authMiddleware, (req, res) => {
    const { id } = req.params;
    const { status } = req.body;
    
    if (!status) {
        return res.status(400).json({ message: '缺少订单状态' });
    }
    
    db.run(
        'UPDATE orders SET status = ? WHERE id = ?',
        [status, id],
        function (err) {
            if (err) {
                console.error('更新订单状态失败:', err.message);
                return res.status(500).json({ message: '更新订单状态失败' });
            }
            
            if (this.changes === 0) {
                return res.status(404).json({ message: '订单不存在' });
            }
            
            res.json({ message: '订单状态更新成功' });
        }
    );
});

// 管理员登录页面
app.get('/admin/login', (req, res) => {
    res.render('login');
});

// 管理员订单管理页面
app.get('/admin/orders', (req, res) => {
    res.render('orders');
});

// 启动服务器
app.listen(PORT, () => {
    console.log(`服务器运行在 http://localhost:${PORT}`);
});

// 优雅关闭数据库连接
process.on('SIGINT', () => {
    db.close((err) => {
        if (err) {
            console.error('关闭数据库连接失败:', err.message);
        } else {
            console.log('已关闭数据库连接');
        }
        process.exit(0);
    });
});