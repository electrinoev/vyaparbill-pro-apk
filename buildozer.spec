[app]
title = VyaparBill Pro
package.name = vyaparbill
package.domain = org.vyapar
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,db,ttf
version = 1.0
requirements = python3,kivy==2.3.0,sqlite3,fpdf,pyjnius,android
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,WRITE_EXTERNAL_STORAGE,READ_EXTERNAL_STORAGE
android.api = 33
android.minapi = 21
android.ndk = 25b
android.build_tools = 33.0.2
android.accept_sdk_license = True
android.archs = arm64-v8a,armeabi-v7a
android.allow_backup = True

[buildozer]
log_level = 2
warn_on_root = 1
