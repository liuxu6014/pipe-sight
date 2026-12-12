import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'

export default function createComponents() {
    return Components({
        // 仅按需引入 Element Plus，不扫描本地 components 目录（本地组件已在 main.js 全局注册）
        dirs: [],
        resolvers: [
            ElementPlusResolver({ importStyle: 'css' })
        ],
        dts: false
    })
}
