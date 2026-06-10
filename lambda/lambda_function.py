import json
import os
import uuid
import urllib.request
import urllib.error
import boto3
from datetime import datetime

dynamodb = boto3.resource('dynamodb', region_name='us-east-1')

DEEPSEEK_API_KEY = os.environ.get('DEEPSEEK_API_KEY', '')
TABLE_NAME = os.environ.get('TABLE_NAME', 'campus-qa-8056-qa-history')
DEEPSEEK_URL = 'https://api.deepseek.com/v1/chat/completions'

SYSTEM_PROMPT = """
你是一个专业的计算机专业课程答疑助手，精通以下领域：
- Python、Java、JavaScript 等编程语言
- 数据结构与算法
- 数据库系统（SQL、NoSQL）
- 操作系统原理
- 计算机网络
- 软件工程

请用清晰、简洁的语言回答问题，代码示例使用 Markdown 格式。
对于代码问题，请提供完整的错误分析和修复方案。
"""

def lambda_handler(event, context):
    print(f"Received event: {json.dumps(event)}")
    
    http_method = event.get('httpMethod', '')
    path = event.get('path', '')
    
    if http_method == 'OPTIONS':
        return build_response(200, '')
    
    try:
        if http_method == 'POST' and '/ask' in path:
            return handle_ask(event)
        elif http_method == 'GET' and '/history' in path:
            return handle_get_history(event)
        elif http_method == 'DELETE' and '/history' in path:
            return handle_clear_history(event)
        else:
            return build_response(404, {'success': False, 'message': '资源未找到'})
    except Exception as e:
        print(f"Error processing request: {str(e)}")
        return build_response(500, {'success': False, 'message': f'服务器内部错误: {str(e)}'})

def handle_ask(event):
    try:
        body = json.loads(event.get('body', '{}'))
        question = body.get('question', '').strip()
        tag = body.get('tag', '').strip()
        
        if not question:
            return build_response(400, {'success': False, 'message': '请输入问题'})
        
        if len(question) > 2000:
            return build_response(400, {'success': False, 'message': '问题长度不能超过 2000 字符'})
        
        answer = call_deepseek_api(question)
        
        if not answer:
            return build_response(500, {'success': False, 'message': 'AI 回答获取失败'})
        
        question_id = str(uuid.uuid4())
        created_at = datetime.utcnow().isoformat() + 'Z'
        
        save_to_dynamodb(question_id, question, answer, created_at, tag)
        
        return build_response(200, {
            'success': True,
            'data': {
                'questionId': question_id,
                'question': question,
                'answer': answer,
                'createdAt': created_at,
                'tag': tag
            }
        })
    except Exception as e:
        print(f"Error in handle_ask: {str(e)}")
        return build_response(500, {'success': False, 'message': f'处理问题失败: {str(e)}'})

def handle_get_history(event):
    try:
        query_params = event.get('queryStringParameters', {}) or {}
        tag = query_params.get('tag', '').strip()
        limit = int(query_params.get('limit', 50))
        
        table = dynamodb.Table(TABLE_NAME)
        
        if tag and tag != '全部':
            response = table.scan(
                FilterExpression=boto3.dynamodb.conditions.Attr('tag').eq(tag),
                Limit=limit
            )
        else:
            response = table.scan(Limit=limit)
        
        items = response.get('Items', [])
        items.sort(key=lambda x: x['createdAt'], reverse=True)
        
        return build_response(200, {
            'success': True,
            'data': items
        })
    except Exception as e:
        print(f"Error in handle_get_history: {str(e)}")
        return build_response(500, {'success': False, 'message': f'获取历史记录失败: {str(e)}'})

def handle_clear_history(event):
    try:
        table = dynamodb.Table(TABLE_NAME)
        
        response = table.scan()
        items = response.get('Items', [])
        
        deleted_count = 0
        
        with table.batch_writer() as batch:
            for item in items:
                batch.delete_item(
                    Key={
                        'questionId': item['questionId'],
                        'createdAt': item['createdAt']
                    }
                )
                deleted_count += 1
        
        return build_response(200, {
            'success': True,
            'message': f'成功删除 {deleted_count} 条记录'
        })
    except Exception as e:
        print(f"Error in handle_clear_history: {str(e)}")
        return build_response(500, {'success': False, 'message': f'清空历史记录失败: {str(e)}'})

def call_deepseek_api(question):
    headers = {
        'Authorization': f'Bearer {DEEPSEEK_API_KEY}',
        'Content-Type': 'application/json'
    }
    
    payload = json.dumps({
        'model': 'deepseek-chat',
        'messages': [
            {'role': 'system', 'content': SYSTEM_PROMPT},
            {'role': 'user', 'content': question}
        ],
        'max_tokens': 2000,
        'temperature': 0.7
    }).encode('utf-8')
    
    try:
        req = urllib.request.Request(DEEPSEEK_URL, data=payload, headers=headers, method='POST')
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read().decode('utf-8'))
        
        if 'choices' in result and len(result['choices']) > 0:
            return result['choices'][0]['message']['content']
        
        return None
    except urllib.error.HTTPError as e:
        print(f"DeepSeek API HTTP error: {str(e)}")
        return None
    except Exception as e:
        print(f"DeepSeek API request failed: {str(e)}")
        return None

def save_to_dynamodb(question_id, question, answer, created_at, tag):
    table = dynamodb.Table(TABLE_NAME)
    
    item = {
        'questionId': question_id,
        'createdAt': created_at,
        'question': question,
        'answer': answer
    }
    
    if tag:
        item['tag'] = tag
    
    table.put_item(Item=item)
    print(f"Saved to DynamoDB: questionId={question_id}")

def build_response(status_code, body, cors=True):
    headers = {
        'Content-Type': 'application/json'
    }
    
    if cors:
        headers.update({
            'Access-Control-Allow-Origin': '*',
            'Access-Control-Allow-Methods': 'GET, POST, DELETE, OPTIONS',
            'Access-Control-Allow-Headers': 'Content-Type, Authorization'
        })
    
    return {
        'statusCode': status_code,
        'headers': headers,
        'body': json.dumps(body, ensure_ascii=False)
    }