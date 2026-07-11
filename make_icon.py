"""Generate commander.ico (and .png) from the shared logo drawing."""
import commander

img = commander.make_logo_image(256)
img.save("commander.ico",
         sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.save("commander.png")
print("wrote commander.ico and commander.png")
