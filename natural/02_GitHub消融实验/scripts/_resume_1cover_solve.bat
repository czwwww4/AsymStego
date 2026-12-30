@echo off
cd /d C:\Users\user\Desktop\ijad_natural_20261106
echo [wrapper] start %date% %time%>> runs\natural\github_issue_62_1cover_solve_20261108.log
python -X utf8 scripts\run_natural_ijad_gh.py ^
  --cases data\github_issue_62_1cover.json ^
  --arms stego --queries q_issue ^
  --out runs\natural\github_issue_62_1cover_solve_20261108 ^
  --timeout 1800 --provider aliyun_plan ^
  --model aliyun_plan/deepseek-v4-flash-0731 ^
  --thinking high --fallback-provider= --resume ^
  >> runs\natural\github_issue_62_1cover_solve_20261108.log 2>&1
echo [wrapper] exit %errorlevel% %date% %time%>> runs\natural\github_issue_62_1cover_solve_20261108.log
