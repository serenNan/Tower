"""测试共用：三台编的常驻台。真名单在本机 .local/residents.json，测试不读它。"""
import resident_restart as restart

restart.RESIDENTS = (
    ("部署台", "deploy-desk", "w9:p8E", "sonnet", "high"),
    ("单部署多用户", "herdr-module-subset", "w9:p8R", "opus", "medium"),
    ("日报台", "herdr-daily-desk", "w9:p7R", "sonnet", "medium"),
)
