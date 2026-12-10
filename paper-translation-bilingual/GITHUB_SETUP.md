# GitHub 公开链接设置说明（+5 分项，当前为待办）

本环境无法创建公开 GitHub 仓库（无 GitHub 凭据），因此本提交包**不含
GITHUB_URL.txt**——按规则缺交本项得 0 分，但不写假链接。

完成以下任一步骤即可补上：

## 方式 A：你本人推送（约 1 分钟）

```bash
# 1. 在 https://github.com/new 创建公开仓库，例如 bilingual-paper-translation（不要勾选私有）
# 2. 在本提交包根目录执行：
git init && git add -A && git commit -m "Reading03: bilingual paragraph-aligned paper translation skill"
git branch -M main
git remote add origin https://github.com/<你的用户名>/bilingual-paper-translation.git
git push -u origin main
# 3. 在提交包根目录写入 GITHUB_URL.txt：
printf 'https://github.com/<你的用户名>/bilingual-paper-translation\n.\n' > GITHUB_URL.txt
# 4. 用未登录浏览器窗口打开该链接确认可见，然后重新提交本题
```

## 方式 B：把仓库地址交给 Agent

如果你已建好公开仓库，把仓库 URL（或含 push 权限的地址）告诉我，
我负责推送、写 GITHUB_URL.txt、用未登录方式验证并重新提交。

第二行约定：GITHUB_URL.txt 第二行为本作品在仓库中的相对路径；整包上传时写 `.`。
