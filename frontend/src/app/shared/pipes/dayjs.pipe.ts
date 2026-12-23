import { Pipe, PipeTransform } from '@angular/core';
import dayjs, { ConfigType } from 'dayjs';
import dayjsLocalizedFormat from 'dayjs/plugin/localizedFormat';
dayjs.extend(dayjsLocalizedFormat);

@Pipe({
  name: 'dayjs',
})
export class DayjsPipe implements PipeTransform {
  transform(value: ConfigType, format = 'L LTS') {
    try {
      const djs = dayjs(value);
      if (djs.isValid()) {
        return djs.format(format);
      }
      return null;
    } catch (e) {
      console.warn(e);
      return null;
    }
  }
}
