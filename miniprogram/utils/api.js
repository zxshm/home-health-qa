/**
 * 获取基础URL
 */
function getBaseUrl() {
  const app = getApp();
  return app.globalData.baseUrl;
}

/**
 * 封装网络请求
 */
function request(options) {
  return new Promise((resolve, reject) => {
    const app = getApp();
    const baseUrl = getBaseUrl();

    // 构建请求头
    const header = {
      'Content-Type': 'application/json',
      ...options.header
    };

    app.backendRequest({
      url: baseUrl + options.url,
      timeout: options.data && options.data.mode === 'agent' ? 105000 : 60000,
      method: options.method || 'GET',
      data: options.data || {},
      header: header,
      success: (res) => {
        if (res.statusCode === 200) {
          resolve(res.data);
        } else {
          reject({
            message: `请求失败: ${res.statusCode}`,
            data: res.data
          });
        }
      },
      fail: (err) => {
        console.error('请求失败:');
        reject({
          message: '网络错误',
          data: err
        });
      }
    });
  });
}

/**
 * 发送聊天消息（普通请求）
 */
function sendChatMessage(message, mode, sessionId) {
  return request({
    url: '/api/chat',
    method: 'POST',
    data: {
      message: message,
      mode: mode,
      session_id: sessionId
    }
  });
}

/**
 * 发送聊天消息（流式请求）
 */
function streamChatMessage(message, mode, sessionId, onData, onComplete, onError) {
  const url = getBaseUrl() + '/api/chat/stream';
  const header = {
    'Content-Type': 'application/json'
  };


  getApp().backendRequest({
    url: url,
    method: 'POST',
    data: {
      message: message,
      mode: mode,
      session_id: sessionId
    },
    header: header,
    enableChunked: true,
    success: (res) => {
      // 微信小程序不支持真正的流式传输
      // 降级为普通请求
      if (res.statusCode === 200) {
        onComplete(res.data);
      } else {
        onError({ message: `请求失败: ${res.statusCode}` });
      }
    },
    fail: (err) => {
      console.error('流式请求失败:');
      onError(err);
    }
  });

  // 由于微信小程序不支持真正的SSE流式传输
  // 暂用普通请求替代
}

/**
 * 预问诊
 */
function triage(symptoms, sessionId) {
  return request({
    url: '/api/triage',
    method: 'POST',
    data: {
      symptoms: symptoms,
      session_id: sessionId
    }
  });
}

/**
 * 医学问答
 */
function qa(question, sessionId) {
  return request({
    url: '/api/qa',
    method: 'POST',
    data: {
      question: question,
      session_id: sessionId
    }
  });
}

/**
 * 检查报告解读
 */
function report(reportContent, sessionId) {
  return request({
    url: '/api/report',
    method: 'POST',
    data: {
      report: reportContent,
      session_id: sessionId
    }
  });
}

/**
 * 用药指导
 */
function medicine(medicineName, question, sessionId) {
  return request({
    url: '/api/medicine',
    method: 'POST',
    data: {
      medicine: medicineName,
      question: question,
      session_id: sessionId
    }
  });
}

/**
 * 医院咨询
 */
function hospital(symptoms, location, sessionId) {
  return request({
    url: '/api/hospital',
    method: 'POST',
    data: {
      symptoms: symptoms,
      location: location,
      session_id: sessionId
    }
  });
}

/**
 * 健康管理
 */
function health(gender, age, height, weight, lifestyle, sessionId) {
  return request({
    url: '/api/health',
    method: 'POST',
    data: {
      gender: gender,
      age: age,
      height: height,
      weight: weight,
      lifestyle: lifestyle,
      session_id: sessionId
    }
  });
}

/**
 * 获取会话历史
 */
function getHistory(sessionId) {
  return request({
    url: '/api/history',
    method: 'GET',
    data: {
      session_id: sessionId
    }
  });
}

/**
 * 清空会话
 */
function clearSession(sessionId) {
  return request({
    url: '/api/clear',
    method: 'POST',
    data: {
      session_id: sessionId
    }
  });
}

/**
 * 健康检查
 */
function healthCheck() {
  return request({
    url: '/api/health',
    method: 'GET'
  });
}

module.exports = {
  request,
  sendChatMessage,
  streamChatMessage,
  triage,
  qa,
  report,
  medicine,
  hospital,
  health,
  getHistory,
  clearSession,
  healthCheck
};
