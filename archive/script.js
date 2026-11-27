let questionList = [];
let currentIndex = 0;
let userAnswers = {};
let currentUserId = "";
let userRole = "";

// 页面切换【已修复，加入myRecordPage】
function showPage(id) {
    document.querySelectorAll("#home,#quiz,#result,#bankPage,#recordPage,#myRecordPage").forEach(el => el.style.display = "none");
    document.getElementById(id).style.display = "block";
}
function backHome(){ showPage("home"); }
function backToHome(){ showPage("home"); }


// 题库管理
function openBankPage(){
    showPage("bankPage");
    loadQuestionList();
}
function openAddModal(){
    document.getElementById("addModal").style.display = "block";
    document.getElementById("q_title").value = "";
    document.getElementById("q_a").value = "";
    document.getElementById("q_b").value = "";
    document.getElementById("q_c").value = "";
    document.getElementById("q_d").value = "";
    document.getElementById("q_ans").value = "";
    document.getElementById("q_type").value = "choice";
    document.getElementById("q_role").value = "student";
    toggleAddForm();
}
function closeAddModal(){
    document.getElementById("addModal").style.display = "none";
}
function openEditModal(id){
    const q = questionList.find(x=>x.id == id);
    if(!q) return;
    document.getElementById("edit_id").value = q.id;
    document.getElementById("edit_title").value = q.title;
    document.getElementById("edit_a").value = q.A || "";
    document.getElementById("edit_b").value = q.B || "";
    document.getElementById("edit_c").value = q.C || "";
    document.getElementById("edit_d").value = q.D || "";
    document.getElementById("edit_ans").value = q.answer || "";
    document.getElementById("edit_type").value = q.type;
    document.getElementById("edit_role").value = q.role;
    toggleEditForm();
    document.getElementById("editModal").style.display = "block";
}
function closeEditModal(){
    document.getElementById("editModal").style.display = "none";
}

// 题型切换：新增弹窗
function toggleAddForm(){
    const t = document.getElementById("q_type").value;
    document.getElementById("choiceArea").style.display = t==="choice"?"block":"none";
}
// 题型切换：编辑弹窗
function toggleEditForm(){
    const t = document.getElementById("edit_type").value;
    document.getElementById("editChoiceArea").style.display = t==="choice"?"block":"none";
}

// 提交新增题目
function submitQuestion(){
    const data = {
        type: document.getElementById("q_type").value,
        title: document.getElementById("q_title").value,
        A: document.getElementById("q_a").value,
        B: document.getElementById("q_b").value,
        C: document.getElementById("q_c").value,
        D: document.getElementById("q_d").value,
        answer: document.getElementById("q_ans").value,
        role: document.getElementById("q_role").value
    };
    fetch("/add_question",{
        method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify(data)
    }).then(r=>r.json()).then(res=>{
        if(res.ok){
            alert("添加成功");
            closeAddModal();
            loadQuestionList();
        }else alert("添加失败");
    })
}
// 保存编辑题目
function submitEdit(){
    const data = {
        id: document.getElementById("edit_id").value,
        type: document.getElementById("edit_type").value,
        title: document.getElementById("edit_title").value,
        A: document.getElementById("edit_a").value,
        B: document.getElementById("edit_b").value,
        C: document.getElementById("edit_c").value,
        D: document.getElementById("edit_d").value,
        answer: document.getElementById("edit_ans").value,
        role: document.getElementById("edit_role").value
    };
    fetch("/edit_question",{
        method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify(data)
    }).then(r=>r.json()).then(res=>{
        if(res.ok){
            alert("修改成功");
            closeEditModal();
            loadQuestionList();
        }else alert("修改失败");
    })
}
// 删除题目
function delQuestion(id){
    if(!confirm("确定删除？")) return;
    fetch("/del_question",{
        method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({id})
    }).then(r=>r.json()).then(res=>{
        if(res.ok) loadQuestionList();
        else alert("删除失败");
    })
}
// 加载题库列表
function loadQuestionList(){
    fetch("/get_questions").then(r=>r.json()).then(list=>{
        questionList = list;
        const tbody = document.getElementById("questionTableBody");
        tbody.innerHTML = "";
        list.forEach(q=>{
            const tr = document.createElement("tr");
            tr.innerHTML = `
                <td>${q.id}</td>
                <td>${q.title}</td>
                <td>${q.type==="choice"?"选择题":"主观题"}</td>
                <td>${q.role}</td>
                <td>
                    <button onclick="openEditModal(${q.id})">编辑</button>
                    <button onclick="delQuestion(${q.id})">删除</button>
                </td>
            `;
            tbody.appendChild(tr);
        })
    })
}

// 开始答题
function loadQuestions(){
    fetch("/get_questions").then(r=>r.json()).then(list=>{
        questionList = list.filter(q=>q.role === userRole);
        if(questionList.length === 0){
            alert("暂无题目，请管理员先添加");
            return;
        }
        currentIndex = 0;
        showPage("quiz");
        renderQuestion();
    })
}

// 渲染当前题目
function renderQuestion(){
    const q = questionList[currentIndex];
    document.getElementById("questionTitle").innerText = q.title;
    document.getElementById("progressText").innerText = `${currentIndex+1}/${questionList.length}`;
    const optWrap = document.getElementById("options");
    const textArea = document.getElementById("textAnsArea");
    const fileInput = document.getElementById("fileUploadMulti");
    const fileListDom = document.getElementById("fileList");
    optWrap.innerHTML = "";

    // 初始化该题答案容器
    if(!userAnswers[q.id]) userAnswers[q.id] = {text:"", files:[]};

    if(q.type === "choice"){
        textArea.style.display = "none";
        fileInput.style.display = "none";
        fileListDom.innerHTML = "";
        const opts = [["A",q.A],["B",q.B],["C",q.C],["D",q.D]];
        opts.forEach(([k,v])=>{
            const div = document.createElement("div");
            div.style.margin="6px 0";
            div.innerHTML = `<label><input type="radio" name="opt" value="${k}" ${userAnswers[q.id]?.val===k?"checked":""}> ${k}. ${v}</label>`;
            optWrap.appendChild(div);
        })
    }else{
        textArea.style.display = "block";
        fileInput.style.display = "block";
        document.getElementById("answerInput").value = userAnswers[q.id].text || "";
        // 渲染已有文件列表，带删除按钮
        renderFileList(q.id);
        // 实时预览绑定
        textArea.oninput = function(){
            const inputVal = document.getElementById("answerInput").value;
            const html = renderAutoLinkAndAttach(inputVal);
            document.getElementById("ansPreviews").innerHTML = html;
        }
        // 选中新文件追加到数组
        fileInput.onchange = function(){
            const files = Array.from(this.files);
            userAnswers[q.id].files.push(...files);
            renderFileList(q.id);
            this.value = "";
        }
        // 进入这一题立刻刷新预览
        textArea.oninput();
    }
}


// 渲染文件列表 + 删除按钮
function renderFileList(qid){
    const dom = document.getElementById("fileList");
    dom.innerHTML = "";
    const fileArr = userAnswers[qid].files;
    fileArr.forEach((f, idx)=>{
        const div = document.createElement("div");
        div.style.margin="3px 0";
        div.innerHTML = `✅ ${f.name} <button style="margin-left:8px;color:red" onclick="removeFile(${qid},${idx})">删除</button>`;
        dom.appendChild(div);
    })
}

// 删除单个文件
function removeFile(qid, idx){
    userAnswers[qid].files.splice(idx,1);
    renderFileList(qid);
}

// 上一题
function previousQuestion(){
    saveCurrentAnswer();
    if(currentIndex>0){
        currentIndex--;
        renderQuestion();
    }
}
// 下一题
function nextQuestion(){
    saveCurrentAnswer();
    if(currentIndex < questionList.length-1){
        currentIndex++;
        renderQuestion();
    }
}
// 保存当前这一题答案（修复读取id错误bug）
function saveCurrentAnswer(){
    const q = questionList[currentIndex];
    if(!userAnswers[q.id]) userAnswers[q.id] = {text:"", files:[]};
    if(q.type === "choice"){
        const sel = document.querySelector('input[name="opt"]:checked');
        if(sel) userAnswers[q.id].val = sel.value;
    }else{
        userAnswers[q.id].text = document.getElementById("answerInput").value;
    }
}

// 提交答卷【循环追加所有文件】
// 提交答卷【循环追加所有文件】
async function submitQuiz(){
    saveCurrentAnswer();

    // ========== 新增：校验全部题目必须作答 ==========
    let allDone = true;
    let unAnsweredTitle = "";
    for(const q of questionList){
        const ans = userAnswers[q.id];
        if(!ans){
            allDone = false;
            unAnsweredTitle = q.title;
            break;
        }
        if(q.type === "choice"){
            // 选择题：必须选中选项val
            if(!ans.val){
                allDone = false;
                unAnsweredTitle = q.title;
                break;
            }
        }else{
            // 主观题：文本不为空，或者上传了文件（二选一即可提交）
            const textEmpty = (!ans.text || ans.text.trim() === "");
            const noFile = (!ans.files || ans.files.length === 0);
            if(textEmpty && noFile){
                allDone = false;
                unAnsweredTitle = q.title;
                break;
            }
        }
    }
    if(!allDone){
        alert(`还有题目未作答：${unAnsweredTitle}\n必须完成全部题目才能提交！`);
        return;
    }
    // ==============================================

    let formData = new FormData();
    formData.append("answers", JSON.stringify(userAnswers));
    formData.append("questions", JSON.stringify(questionList));
    formData.append("uid", currentUserId);

    for(const q of questionList){
        const ans = userAnswers[q.id];
        if(!ans || !ans.files || ans.files.length === 0) continue;
        ans.files.forEach((f,idx)=>{
            formData.append(`file_${q.id}_${idx}`, f);
        })
    }
    const res = await fetch("/submit_quiz", {method:"POST", body:formData});
    const data = await res.json();
    document.getElementById("resultText").innerText = data.report;
    showPage("result");
}

function copyAiComment(){
    const txt = document.getElementById("resultText").innerText;
    navigator.clipboard.writeText(txt).then(()=>alert("已复制"));
}

// -------- 核心：自动识别http链接 + 附件渲染（预览、教师答卷共用）【顺序修复：先链接，后附件标记】 --------
function renderAutoLinkAndAttach(text){
    const attachList = [];

    // 第一步：优先匹配链接，遇到 | 就停止匹配（适配你的附件标记格式）
    text = text.replace(/(https?:\/\/[^\s]+?)(?=\||\n|$)/g,
        '<a href="$1" target="_blank" rel="noopener noreferrer" style="color:#0066cc;">$1</a>');

    // 第二步：提取附件标记，存起来替换成占位符
    text = text.replace(/\|attachPath:(.*?)\|attachName:(.*?)\|/g, (m,path,name)=>{
        attachList.push({path,name});
        return "\n@@ATTACH_SAFE_"+attachList.length+"@@\n";
    });

    // 第三步：还原图片/文件附件
    attachList.forEach((att,i)=>{
        const key = "@@ATTACH_SAFE_"+(i+1)+"@@";
        const ext = att.name.split('.').pop().toLowerCase();
        const imgExts = ["jpg","jpeg","png","gif","bmp","webp"];
        let html;
        if(imgExts.includes(ext)){
            html = `<br><a href="${att.path}" target="_blank" rel="noopener noreferrer">
                <img src="${att.path}" style="max-width:350px;cursor:pointer;border:1px solid #eee;">
            </a>
            <div>图片：${att.name}</div>`;
        }else{
            html = `<br><a href="${att.path}" target="_blank" rel="noopener noreferrer" style="color:#0066cc;">📄 ${att.name}</a>`;
        }
        text = text.replace(key, html);
    })

    text = text.replace(/\n/g,"<br>");
    return text;
}



// 教师查看答卷记录
function openRecordPage(){
    showPage("recordPage");
    fetch("/get_records").then(r=>r.json()).then(list=>{
        const wrap = document.getElementById("historyList");
        wrap.innerHTML = "";
        window.recordCache = list;
        list.forEach((item, idx)=>{
            const div = document.createElement("div");
            div.style.border="1px solid #aaa;padding:10px;margin:8px 0";
            div.innerHTML = `
                <p>学生ID：${item.uid}</p>
                <button onclick="viewRecord(${idx})">查看详情+打分</button>
                <div id="record-detail-${idx}" style="margin-top:10px;"></div>
            `;
            wrap.appendChild(div);
        })
    })
}

// 打开单条答卷详情
async function viewRecord(idx){
    const allRecords = window.recordCache;
    if(!allRecords) return;
    const recordItem = allRecords[idx];
    const recordId = recordItem.id;
    const scoreMap = await fetch(`/get_score/${recordId}`).then(r=>r.json());
    let content = recordItem.content;
    let blocks = content.split("【");
    let html = "";
    blocks.forEach(block=>{
        if(!block.trim()) return;
        if(block.startsWith("选择题】")){
            html += `<div style="background:#f3f3f3;padding:6px;margin:4px 0;">【${renderAutoLinkAndAttach(block)}</div>`
        }else if(block.startsWith("主观题】")){
            let qidMatch = block.match(/qid:(\d+)/);
            let qid = qidMatch ? qidMatch[1] : "";
            let qTitle = block.split("回答：")[0];
            let ansTextRaw = block.split("回答：")[1];

            console.log("原始回答文本：", ansTextRaw);

            ansTextRaw = ansTextRaw.replace(/&#58;/g,":")
                                   .replace(/&lt;/g,"<")
                                   .replace(/&gt;/g,">")
                                   .replace(/&amp;/g,"&");
            let ansHtml = renderAutoLinkAndAttach(ansTextRaw);

            const oldScore = scoreMap[qid]?.score ?? "";
            const oldComment = scoreMap[qid]?.comment ?? "";

            html += `
            <div style="border:1px solid #666;padding:8px;margin:6px 0;">
                <div>【主观题】${qTitle}</div>
                <div>学生回答：${ansHtml}</div>
                <br>
                ${(userRole==="teacher" || userRole==="manager") ? `
                    <div>打分（0~100）：
                        <input type="number" min="0" max="100" step="0.5" id="s_${recordId}_${qid}" value="${oldScore}" style="width:80px">
                        <span>评语：</span>
                        <input type="text" id="c_${recordId}_${qid}" value="${oldComment}" style="width:220px">
                        <button onclick="saveOneScore(${recordId},'${qid}')">保存打分</button>
                    </div>
                `:`<div>得分：${oldScore||"暂未打分"}</div>`}
            </div>`
        }
    })
    document.getElementById(`record-detail-${idx}`).innerHTML = html;
}

// 保存单题打分
function saveOneScore(recordId,qid){
    const scoreInput = document.getElementById(`s_${recordId}_${qid}`);
    const score = Number(scoreInput.value);
    const comment = document.getElementById(`c_${recordId}_${qid}`).value;

    if(isNaN(score)){
        alert("请输入合法数字分数！");
        return;
    }
    if(score < 0 || score > 100){
        alert("分数范围必须在 0 ~ 100 之间！");
        return;
    }

    fetch("/save_score",{
        method:"POST",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({record_id:recordId, qid:qid, score:score, comment:comment})
    }).then(res=>res.json()).then(ret=>{
        if(ret.ok){
            alert("打分保存成功！");
        }else{
            alert(ret.msg);
        }
    })
}

// 登录、用户信息、暗色、退出
function setUserInfo(uid, role){
    currentUserId = uid;
    userRole = role;
    document.getElementById("roleText").innerText = "当前身份："+role;
}
function logout(){
    fetch("/logout").then(()=>{
        location.href="/login";
    })
}
function toggleDarkMode(){
    document.body.classList.toggle("dark");
}
// 打开我的答卷页面
function openMyRecordPage(){
    showPage("myRecordPage");
    document.getElementById("myRecordDetailWrap").style.display = "none";
    loadMyRecordList();
}

// 加载自己的答卷列表
function loadMyRecordList(){
    fetch("/api/my_record_list")
    .then(res=>res.json())
    .then(ret=>{
        if(ret.code!==200){
            alert(ret.msg);
            return;
        }
        let html = "";
        if(ret.data.length === 0){
            html = "<p style='color:#777'>你还没有提交过答卷</p>";
        }else{
            ret.data.forEach(item=>{
                html += `
                <div style="border:1px solid #ddd;padding:10px;margin:8px 0;border-radius:6px;">
                    <div>答卷编号：${item.record_id}</div>
                    <button onclick="viewMyRecordDetail(${item.record_id})">查看答卷与教师评语</button>
                </div>
                `
            })
        }
        document.getElementById("myRecordListWrap").innerHTML = html;
    })
}

// 查看答卷详情 + 渲染答案、图片、链接、打分评语
// 查看答卷详情 + 渲染答案、图片、链接、打分评语
function viewMyRecordDetail(recordId){
    fetch(`/api/my_record_detail/${recordId}`)
    .then(res=>res.json())
    .then(ret=>{
        if(ret.code!==200){
            alert(ret.msg);
            return;
        }
        const content = ret.content;
        const scoreMap = ret.score_map;
        let html = "";
        const blocks = content.split("【").filter(b=>b.trim());
        blocks.forEach(block=>{
            if(block.startsWith("选择题】")){
                // 选择题渲染
                let body = block.replace("选择题】","");
                html += `<div style="background:#f5f7fa;padding:10px;margin:8px 0;border-radius:6px;">
                    <strong>【选择题】</strong>${renderAutoLinkAndAttach(body)}
                </div>`
            }else if(block.startsWith("主观题】")){
                let qidMatch = block.match(/qid:(\d+)/);
                let qid = qidMatch ? qidMatch[1] : "";
                let left = block.split("回答：")[0];
                let ansRaw = block.split("回答：")[1] ?? "";
                let ansHtml = renderAutoLinkAndAttach(ansRaw);
                const scoreInfo = scoreMap[qid] || {score:"暂未打分", comment:"暂无评语"};
                html += `
                <div style="border:1px solid #666;padding:10px;margin:8px 0;border-radius:6px;">
                    <strong>【主观题】${left}</strong>
                    <div style="margin:6px 0;">你的作答：${ansHtml}</div>
                    <div style="color:#2563eb;font-weight:bold;margin-top:8px;">
                        ✅ 教师打分：${scoreInfo.score} &nbsp;&nbsp; 评语：${scoreInfo.comment}
                    </div>
                </div>`
            }
        })
        document.getElementById("myRecordListWrap").style.display = "none";
        document.getElementById("myRecordDetailWrap").innerHTML = html + `<br><button onclick="backToListMyRecord()">返回列表</button>`;
        document.getElementById("myRecordDetailWrap").style.display = "block";
    })
}


function backToListMyRecord(){
    document.getElementById("myRecordDetailWrap").style.display = "none";
    document.getElementById("myRecordListWrap").style.display = "block";
}

// 复用你之前写好的 renderRecordContent（解析链接、图片、附件，可跳转、预览）
// 确保这个函数已经存在：用来把文本里的图片、文件、外链渲染成可点击的a标签和图片
