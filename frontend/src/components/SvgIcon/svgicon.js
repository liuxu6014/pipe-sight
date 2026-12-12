// Element Plus 图标按需注册：仅全局注册模板中未显式 import 的图标
// （其余图标均已通过 `import { X } from '@element-plus/icons-vue'` 被 tree-shake）
import {
    Back, CircleClose, Close, CoffeeCup, Collection, Cpu, Document,
    Key, MessageBox, Monitor, Odometer, PictureFilled, PieChart, Plus,
    QuestionFilled, RefreshRight, Right, Search, Select, Tickets, Upload,
    UploadFilled, User
} from '@element-plus/icons-vue'

const icons = {
    Back, CircleClose, Close, CoffeeCup, Collection, Cpu, Document,
    Key, MessageBox, Monitor, Odometer, PictureFilled, PieChart, Plus,
    QuestionFilled, RefreshRight, Right, Search, Select, Tickets, Upload,
    UploadFilled, User
}

export default {
    install: (app) => {
        for (const name in icons) {
            const componentConfig = icons[name]
            app.component(componentConfig.name, componentConfig)
        }
    },
}
